"use strict"

// Keeps S3 compatible storage bucket (e.g. Cloudflare R2, AWS S3, MinIO) in sync with the submissions database
// Relies on ETag of single part uploads being MD5 of object content, to detect unchanged objects
//
// Bucket layout:
//   chunks.json                               - JSON array of current chunks [{First, Last, Revision}]
//   chunks/{FirstID}-{LastID}.{Revision}.json - JSON array of all reports with IDs in [FirstID, LastID]
//   reports/{ID}.json                         - JSON object of a single report
// All objects are brotli compressed and stored with "Content-Encoding: br"
// Revision is MD5 of compressed chunk content (same as its ETag), so a changed chunk gets a new URL and every chunk/report URL is immutable
// This lets clients cache chunks and reports indefinitely, and only refresh chunks.json every few minutes
// chunks.json is uploaded only after all chunks it references are uploaded
//
// Chunks cover IDs [1, LatestID] and are split into power of 2 sizes, largest first
// e.g. for LatestID = 1027 chunks are 1-1024, 1025-1026, 1027-1027
// Since IDs are never reused, deleting a report only rewrites the chunk that contained it
// (so chunks may contain fewer reports than their ID range)

import crypto from 'crypto';
import util from 'util';
import zlib from 'zlib';
import {
    S3Client,
    PutObjectCommand,
    DeleteObjectCommand,
    ListObjectsV2Command,
} from '@aws-sdk/client-s3';

import database_common from './database_common.js';

const manifestKey = 'chunks.json'
const chunkPrefix = 'chunks/'
const reportPrefix = 'reports/'

const syncDebounceMs = 5 * 1000
const retryInitialDelayMs = 30 * 1000
const retryMaxDelayMs = 10 * 60 * 1000
// Outdated objects are kept for a while, so clients with a previously fetched chunks.json can still download them
// Must be comfortably longer than chunks.json max-age, which can stack between CDN and browser caches
const deleteGracePeriodMs = 30 * 60 * 1000
const deleteCheckIntervalMs = 60 * 1000
const immutableCacheControl = 'public, max-age=31536000, immutable'
const manifestCacheControl = 'public, max-age=300'
const maxParallelOperations = 8

const brCompress = util.promisify(zlib.brotliCompress)

function CompressJSON(jsonString) {
    const buffer = Buffer.from(jsonString)
    return brCompress(buffer, {
        params: {
            [zlib.constants.BROTLI_PARAM_MODE]: zlib.constants.BROTLI_MODE_TEXT,
            [zlib.constants.BROTLI_PARAM_QUALITY]: zlib.constants.BROTLI_MAX_QUALITY,
            [zlib.constants.BROTLI_PARAM_LGWIN]: zlib.constants.BROTLI_MAX_WINDOW_BITS,
            [zlib.constants.BROTLI_PARAM_SIZE_HINT]: buffer.length,
        }
    })
}

function MD5(buffer) {
    return crypto.createHash('md5').update(buffer).digest('hex')
}

function StripETagQuotes(etag) {
    return etag ? etag.replace(/"/g, '') : etag
}

// Splits IDs [1, latestID] into chunks with power of 2 sizes, largest first
export function ComputeChunkLayout(latestID) {
    let result = []
    let first = 1
    let remaining = latestID
    while (remaining > 0) {
        let size = 1
        while (size * 2 <= remaining) {
            size *= 2
        }
        result.push({ first: first, last: first + size - 1 })
        first += size
        remaining -= size
    }
    return result
}

function ChunkRangeName(chunk) {
    return `${chunk.first}-${chunk.last}`
}

function ChunkKey(chunk, revision) {
    return `${chunkPrefix}${ChunkRangeName(chunk)}.${revision}.json`
}

function ReportKey(id) {
    return `${reportPrefix}${id}.json`
}

async function RunParallel(items, maxParallel, callback) {
    let index = 0
    async function Worker() {
        while (index < items.length) {
            const item = items[index++]
            await callback(item)
        }
    }
    let workers = []
    for (let i = 0; i < Math.min(maxParallel, items.length); i++) {
        workers.push(Worker())
    }
    await Promise.all(workers)
}

export default class ReportStorage {
    #db
    #client
    #bucket

    #getLatestIDStatement
    #getAllIDsStatement
    #getReportStatement
    #getReportRangeStatement

    // Key -> ETag (MD5 of content) of objects we believe are in the bucket
    #remoteObjects = new Map()
    // Key -> timestamp after which the key can be deleted
    #pendingDeletes = new Map()

    // Chunk range name -> revision of currently published chunks
    #chunkRevisions = new Map()

    #needFullSync = true
    #dirtyIDs = new Set()

    #syncTimer = null
    #syncInProgress = false
    #retryDelayMs = retryInitialDelayMs

    constructor(db, config) {
        this.#db = db
        this.#bucket = config.bucket
        this.#client = new S3Client({
            region: config.region,
            endpoint: config.endpoint,
            forcePathStyle: config.forcePathStyle,
            credentials: {
                accessKeyId: config.accessKeyID,
                secretAccessKey: config.secretAccessKey,
            },
            // Only send checksums when the operation requires them, for compatibility with S3 compatible services
            requestChecksumCalculation: 'WHEN_REQUIRED',
            responseChecksumValidation: 'WHEN_REQUIRED',
        })

        this.#getLatestIDStatement = db.prepare("SELECT seq FROM sqlite_sequence WHERE name = 'Submissions'")
        this.#getAllIDsStatement = db.prepare("SELECT ID FROM Submissions")
        this.#getReportStatement = db.prepare("SELECT * FROM Submissions WHERE ID = ?")
        this.#getReportRangeStatement = db.prepare("SELECT * FROM Submissions WHERE ID BETWEEN ? AND ? ORDER BY ID")

        setInterval(() => this.#processPendingDeletes(), deleteCheckIntervalMs)
    }

    async #uploadManifest(layout) {
        const manifest = layout.map(chunk => ({
            First: chunk.first,
            Last: chunk.last,
            Revision: this.#chunkRevisions.get(ChunkRangeName(chunk)),
        }))
        return this.#upload(manifestKey, await CompressJSON(JSON.stringify(manifest)), manifestCacheControl)
    }

    // Starts initial full synchronization
    Start() {
        this.#scheduleSync(0)
    }

    // Must be called whenever a report is added or removed
    MarkReportChanged(id) {
        this.#dirtyIDs.add(Number(id))
        this.#scheduleSync(syncDebounceMs)
    }

    #getLatestID() {
        const row = this.#getLatestIDStatement.get()
        return row ? row.seq : 0
    }

    #scheduleSync(delayMs) {
        if (this.#syncTimer) {
            return
        }
        this.#syncTimer = setTimeout(() => {
            this.#syncTimer = null
            this.#runSync()
        }, delayMs)
    }

    async #runSync() {
        if (this.#syncInProgress) {
            // Will be rescheduled after current sync finishes
            return
        }
        this.#syncInProgress = true

        let succeeded = false
        try {
            await this.#sync()
            succeeded = true
        }
        catch (e) {
            console.log('Storage sync failed')
            console.log(e)
        }

        this.#syncInProgress = false

        if (succeeded) {
            this.#retryDelayMs = retryInitialDelayMs
            if (this.#dirtyIDs.size > 0) {
                this.#scheduleSync(syncDebounceMs)
            }
        }
        else {
            console.log(`Retrying storage sync in ${this.#retryDelayMs / 1000} seconds`)
            clearTimeout(this.#syncTimer)
            this.#syncTimer = null
            this.#scheduleSync(this.#retryDelayMs)
            this.#retryDelayMs = Math.min(this.#retryDelayMs * 2, retryMaxDelayMs)
        }
    }

    async #listRemoteObjects() {
        let result = new Map()
        for (const prefix of [manifestKey, chunkPrefix, reportPrefix]) {
            let continuationToken = undefined
            do {
                const response = await this.#client.send(new ListObjectsV2Command({
                    Bucket: this.#bucket,
                    Prefix: prefix,
                    ContinuationToken: continuationToken,
                }))
                for (const object of response.Contents ?? []) {
                    result.set(object.Key, StripETagQuotes(object.ETag))
                }
                continuationToken = response.IsTruncated ? response.NextContinuationToken : undefined
            } while (continuationToken)
        }
        return result
    }

    #buildChunk(chunk) {
        let rows = this.#getReportRangeStatement.all([chunk.first, chunk.last])
        rows = rows.map(database_common.unpackDatabaseObject)
        return CompressJSON(JSON.stringify(rows))
    }

    #buildReport(id) {
        let row = this.#getReportStatement.get([id])
        if (row === undefined) {
            // Removed after sync started, will be handled by next sync
            return null
        }
        return CompressJSON(JSON.stringify(database_common.unpackDatabaseObject(row)))
    }

    // Uploads object, unless bucket already has identical one
    async #upload(key, buffer, cacheControl = immutableCacheControl) {
        const md5 = MD5(buffer)
        if (this.#remoteObjects.get(key) === md5) {
            return false
        }

        const response = await this.#client.send(new PutObjectCommand({
            Bucket: this.#bucket,
            Key: key,
            Body: buffer,
            ContentType: 'application/json',
            ContentEncoding: 'br',
            CacheControl: cacheControl,
        }))

        this.#remoteObjects.set(key, StripETagQuotes(response.ETag) ?? md5)
        this.#pendingDeletes.delete(key)
        return true
    }

    async #sync() {
        const isFullSync = this.#needFullSync
        const dirtyIDs = this.#dirtyIDs
        this.#dirtyIDs = new Set()

        try {
            if (isFullSync) {
                console.log('Starting full storage sync')
                this.#remoteObjects = await this.#listRemoteObjects()
                console.log(`Storage bucket has ${this.#remoteObjects.size} objects`)
            }

            // IDs inserted/removed after this point are handled by the next sync
            const latestID = this.#getLatestID()
            const layout = ComputeChunkLayout(latestID)

            const existingIDs = isFullSync
                ? this.#getAllIDsStatement.all().map(row => row.ID)
                : [...dirtyIDs].filter(id => this.#getReportStatement.get([id]) !== undefined)
            const existingIDSet = new Set(existingIDs)

            const chunksToBuild = layout.filter(chunk => {
                if (isFullSync || !this.#chunkRevisions.has(ChunkRangeName(chunk))) {
                    return true
                }
                for (const id of dirtyIDs) {
                    if (id >= chunk.first && id <= chunk.last) {
                        return true
                    }
                }
                return false
            })

            let tasks = []
            let newRevisions = new Map()
            for (const chunk of chunksToBuild) {
                tasks.push(async () => {
                    const buffer = await this.#buildChunk(chunk)
                    const revision = MD5(buffer)
                    newRevisions.set(ChunkRangeName(chunk), revision)
                    return this.#upload(ChunkKey(chunk, revision), buffer)
                })
            }
            for (const id of existingIDs) {
                tasks.push(async () => {
                    const buffer = await this.#buildReport(id)
                    return buffer !== null && this.#upload(ReportKey(id), buffer)
                })
            }

            let uploadedCount = 0
            await RunParallel(tasks, maxParallelOperations, async (task) => {
                if (await task()) {
                    uploadedCount++
                }
            })

            // All uploads succeeded, switch clients to new chunks via chunks.json
            for (const [rangeName, revision] of newRevisions) {
                this.#chunkRevisions.set(rangeName, revision)
            }
            const layoutRangeNames = new Set(layout.map(ChunkRangeName))
            for (const rangeName of [...this.#chunkRevisions.keys()]) {
                if (!layoutRangeNames.has(rangeName)) {
                    this.#chunkRevisions.delete(rangeName)
                }
            }
            if (await this.#uploadManifest(layout)) {
                uploadedCount++
            }

            // Schedule removal of objects that are no longer needed
            const currentChunkKeys = new Set(layout.map(chunk => ChunkKey(chunk, this.#chunkRevisions.get(ChunkRangeName(chunk)))))
            const deleteAfter = Date.now() + deleteGracePeriodMs
            let outdatedKeys = []
            for (const key of this.#remoteObjects.keys()) {
                if (key.startsWith(chunkPrefix)) {
                    if (!currentChunkKeys.has(key)) {
                        outdatedKeys.push(key)
                    }
                }
                else if (key.startsWith(reportPrefix)) {
                    const id = Number(key.slice(reportPrefix.length, -'.json'.length))
                    const isOutdated = isFullSync
                        ? !existingIDSet.has(id)
                        : dirtyIDs.has(id) && !existingIDSet.has(id)
                    if (isOutdated) {
                        outdatedKeys.push(key)
                    }
                }
            }
            for (const key of outdatedKeys) {
                if (!this.#pendingDeletes.has(key)) {
                    this.#pendingDeletes.set(key, deleteAfter)
                }
            }
            // Never delete objects that are in use again
            for (const key of currentChunkKeys) {
                this.#pendingDeletes.delete(key)
            }
            for (const id of existingIDs) {
                this.#pendingDeletes.delete(ReportKey(id))
            }

            this.#needFullSync = false
            console.log(`Storage sync finished. Latest ID ${latestID}, uploaded ${uploadedCount} objects, ${this.#pendingDeletes.size} objects pending deletion`)
        }
        catch (e) {
            // Retry same work on next sync
            for (const id of dirtyIDs) {
                this.#dirtyIDs.add(id)
            }
            throw e
        }
    }

    async #processPendingDeletes() {
        // Don't delete while sync is in progress, to avoid racing with uploads of the same key
        if (this.#syncInProgress || this.#pendingDeletes.size == 0) {
            return
        }

        const now = Date.now()
        const keys = [...this.#pendingDeletes].filter(([_, deleteAfter]) => deleteAfter <= now).map(([key, _]) => key)
        await RunParallel(keys, maxParallelOperations, async (key) => {
            try {
                await this.#client.send(new DeleteObjectCommand({ Bucket: this.#bucket, Key: key }))
                this.#pendingDeletes.delete(key)
                this.#remoteObjects.delete(key)
                console.log(`Deleted outdated storage object ${key}`)
            }
            catch (e) {
                // Will be retried on next check
                console.log(`Failed to delete storage object ${key}`)
                console.log(e)
            }
        })
    }
}
