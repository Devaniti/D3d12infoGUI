"use strict"

// Get the directory of the current script
const scriptDirectory = import.meta.dirname;
// Change the current working directory to the script's directory
process.chdir(scriptDirectory);

import fs from 'fs';
import https from 'https';
import http from 'http';
import express from 'express';
import cors from 'cors';
import compression from 'compression';
import Database from 'better-sqlite3';
import semver from 'semver';

// Local imports - file extensions are mandatory in ESM
import upgrade from './upgrade.js';
import database_common from './database_common.js';
import notification_handler from './notification_handler.js';
import ReportStorage from './report_storage.js';

const databaseFolder = 'Database/'
const databasePath = databaseFolder + 'main.db'

const apiPort = process.env.D3D12INFODB_CUSTOM_PORT ? process.env.D3D12INFODB_CUSTOM_PORT : 50854;

console.log('Initializing')

if (!fs.existsSync(databaseFolder)) {
    fs.mkdirSync(databaseFolder);
}

const api = express()
let db = new Database(databasePath)
console.log(`Opened database ${databasePath}`)

upgrade.upgradeDatabase(db)

const getLatestReportIDStatement = db.prepare("SELECT seq FROM sqlite_sequence WHERE name = 'Submissions'")
function getLatestReportID() {
    const row = getLatestReportIDStatement.get()
    return row ? row.seq : 0
}
console.log(`Latest report ID is ${getLatestReportID()}`)

console.log("Database is ready")

if (!process.env.S3Endpoint || !process.env.S3Bucket || !process.env.S3AccessKeyID || !process.env.S3SecretAccessKey) {
    console.log("FATAL ERROR: Report storage is not configured. S3Endpoint, S3Bucket, S3AccessKeyID and S3SecretAccessKey must be set.")
    process.exit(1)
}

const reportStorage = new ReportStorage(db, {
    endpoint: process.env.S3Endpoint,
    region: process.env.S3Region || 'auto',
    forcePathStyle: process.env.S3ForcePathStyle == '1',
    accessKeyID: process.env.S3AccessKeyID,
    secretAccessKey: process.env.S3SecretAccessKey,
    bucket: process.env.S3Bucket,
})
reportStorage.Start()

function isObjectAllowedInDB(inObj) {
    try
    {
        let isAllowed = true;
        database_common.submitRequiredProperites.forEach(p => {
            if (inObj[p] == null) {
                console.log(`Missing property ${p}`)
                isAllowed = false
            }
        })
        let tailData = JSON.parse(inObj["Data"])
        database_common.submitDisallowedProperties.forEach(p => {
            let keys = p.split(".")
            let current = tailData
            let depth = 0
            for (; depth < keys.length; depth++) {
                if (current[keys[depth]] == null) {
                    break
                }
                current = current[keys[depth]]
            }
            if (depth == keys.length)
            {
                console.log(`Disallowed property ${p}`)
                isAllowed = false
            }
        })
        if (!isAllowed) {
            console.log("isObjectAllowedInDB - object disallowed")
        }
        return isAllowed
    }
    catch (e)
    {
        console.log(`isObjectAllowedInDB error ${e}. Disallowing submission.`)
        return false
    }
}

api.use(express.json())
api.use(express.urlencoded({ extended: true }))
api.use(cors())
api.use(compression())
api.disable('etag')

api.get('/', (req, res) => {
    res.send('Server is up')
})

const isSubmittedStatement = db.prepare(database_common.convertToSqlSelectIDQuery("Submissions", database_common.submitUniqueProperites, "LIMIT 1"))
api.post('/is_submitted', (req, res) => {
    try {
        let newSubmission = req.body
        if (typeof newSubmission !== 'object' || newSubmission instanceof Array) {
            res.status(400)
            res.send('Bad submission format')
            return
        }

        newSubmission = database_common.packUniqueProperties(newSubmission)
        let parameterList = database_common.convertObjectToArrayOfValues(database_common.submitUniqueProperites, newSubmission)

        let rows = isSubmittedStatement.all(parameterList)
        if (rows.length == 0) {
            res.status(204)
            res.send()
        }
        else {
            rows = rows[0].ID
            res.send(JSON.stringify(rows))
        }
    }
    catch (e) {
        console.log('DB Error')
        console.log(e)

        res.status(500)
        res.send('DB Error')
        return
    }
})

const postSubmissionStatement = db.prepare(database_common.convertToSqlInsertQuery("Submissions", database_common.submitAllProperties))
api.post('/post_submission', (req, res) => {
    try {
        let newSubmission = req.body
        if (typeof newSubmission !== 'object' || newSubmission instanceof Array) {
            res.status(400)
            res.send('Bad submission format')
            return
        }

        newSubmission = database_common.packDatabaseObject(newSubmission)

        if (!isObjectAllowedInDB(newSubmission)) {
            res.status(400)
            res.send('Bad submission format')
            return
        }

        if (semver.lt(newSubmission["Header.Version"], "3.17.0")) {
            res.status(400)
            res.send('Unsupported D3d12info version. Please use newer D3d12infoGUI version to submit.')
            return
        }

        let isSubmittedParameterList = database_common.convertObjectToArrayOfValues(database_common.submitUniqueProperites, newSubmission)
        let parameterList = database_common.convertObjectToArrayOfValues(database_common.submitAllProperties, newSubmission)

        let submitted = isSubmittedStatement.all(isSubmittedParameterList)
        if (submitted.length != 0) {
            res.status(400)
            res.send("Already submitted")
            return
        }

        let info = postSubmissionStatement.run(parameterList)

        res.send("" + info.lastInsertRowid)
        reportStorage.MarkReportChanged(info.lastInsertRowid)

        console.log(`Inserted submission ID ${info.lastInsertRowid} - ${newSubmission["DXGI_ADAPTER_DESC3.Description"]}`)

        let notification = {
            "title": newSubmission["DXGI_ADAPTER_DESC3.Description"],
            "url": `https://d3d12infodb.boolka.dev/ID?ID=${info.lastInsertRowid}`,
            "fields": [
                {
                    "name": "Vendor",
                    "value": notification_handler.formatVendor(newSubmission["DXGI_ADAPTER_DESC3.VendorId"]),
                    "inline": true
                },
                {
                    "name": "Driver Version",
                    "value": notification_handler.formatDriverVersion(newSubmission["CheckInterfaceSupport.UMDVersion"]),
                    "inline": true
                },
                {
                    "name": "VRAM",
                    "value": notification_handler.formatVRAM(newSubmission["DXGI_ADAPTER_DESC3.DedicatedVideoMemory"]),
                    "inline": true
                },
                {
                    "name": "D3d12info Version",
                    "value": newSubmission["Header.Version"],
                    "inline": true
                },
                {
                    "name": "Preview Agility SDK?",
                    "value": newSubmission["Header.Using preview Agility SDK"] ? "Yes" : "No",
                    "inline": true
                }
            ]
        }

        if (process.env.SubmissionRemovalPassword) {
            notification.fields.push({
                "name": "Remove submission",
                "value": `[x](https://d3d12infodbapi.boolka.dev/remove_submission?ID=${info.lastInsertRowid}&password=${process.env.SubmissionRemovalPassword})`,
                "inline": true
            })
        }

        notification_handler.notify(notification)

        return
    }
    catch (e) {
        console.log('DB Error')
        console.log(e)

        res.status(500)
        res.send('DB Error')
        return
    }
})

if (process.env.SubmissionRemovalPassword) {
    const removeSubmissionStatement = db.prepare("DELETE FROM Submissions WHERE ID = ?")
    api.get('/remove_submission', (req, res) => {
        const password = req.query.password
        const ID = Number(req.query.ID)

        if (password !== process.env.SubmissionRemovalPassword) {
            res.status(401)
            res.send('Unauthorized')
            console.log('Unauthorized removal attempt')
            return
        }

        if (!ID) {
            res.status(400)
            res.send('ID is missing')
            console.log('Failed removal attempt. ID is missing.')
            return
        }

        if (!Number.isInteger(ID) || ID < 1 || ID > getLatestReportID()) {
            res.status(400)
            res.send('ID is not a valid number')
            console.log('Failed removal attempt. ID is not a valid number.')
            return
        }

        try {
            const info = removeSubmissionStatement.run(ID)
            if (info.changes === 0) {
                res.status(404)
                res.send('Submission not found')
                console.log(`Failed removal attempt. Submission not found ID ${ID}.`)
                return
            }
            res.send('OK')
            reportStorage.MarkReportChanged(ID)
            console.log(`Removed submission ID ${ID}`)
        }
        catch (e) {
            console.log('DB Error')
            console.log(e)

            res.status(500)
            res.send('DB Error')
            return
        }
    })
}

if (process.env.SSLKey && process.env.SSLCert) {
    console.log('Starting HTTPS Server')
    const options = {
        key: fs.readFileSync(process.env.SSLKey),
        cert: fs.readFileSync(process.env.SSLCert),
    }
    https.createServer(options, api).listen(apiPort, () => {
        console.log(`Started HTTPS Server on port ${apiPort}`)
    })
}
else {
    console.log('Starting HTTP Server')
    http.createServer(api).listen(apiPort, () => {
        console.log(`Started HTTP Server on port ${apiPort}`)
    })
}
