// Uploads packaged agent skill archive to the root of the storage bucket
// Called by build_scripts/upload_skill.ps1, uses same S3* environment variables as the database service
//
// Usage: node upload_skill.mjs <path to D3d12infoDB-skill.zip>

import fs from 'fs';
import path from 'path';
import { S3Client, PutObjectCommand } from '@aws-sdk/client-s3';

// URL doesn't change between versions, so only cache for a short time
const cacheControl = 'public, max-age=300'

const zipFile = process.argv[2]
if (!zipFile) {
    console.error('Usage: node upload_skill.mjs <path to D3d12infoDB-skill.zip>')
    process.exit(1)
}

const missingVariables = ['S3Endpoint', 'S3Bucket', 'S3AccessKeyID', 'S3SecretAccessKey'].filter(name => !process.env[name])
if (missingVariables.length > 0) {
    console.error(`Storage is not configured. Missing environment variables: ${missingVariables.join(', ')}`)
    process.exit(1)
}

const client = new S3Client({
    region: process.env.S3Region || 'auto',
    endpoint: process.env.S3Endpoint,
    forcePathStyle: process.env.S3ForcePathStyle == '1',
    credentials: {
        accessKeyId: process.env.S3AccessKeyID,
        secretAccessKey: process.env.S3SecretAccessKey,
    },
    // Same as in report_storage.js, for compatibility with S3 compatible services
    requestChecksumCalculation: 'WHEN_REQUIRED',
    responseChecksumValidation: 'WHEN_REQUIRED',
})

const key = path.basename(zipFile)
await client.send(new PutObjectCommand({
    Bucket: process.env.S3Bucket,
    Key: key,
    Body: fs.readFileSync(zipFile),
    ContentType: 'application/zip',
    CacheControl: cacheControl,
}))
console.log(`Uploaded ${key}`)
