[![CI](https://github.com/Devaniti/D3d12infoGUI/actions/workflows/CI.yml/badge.svg)](https://github.com/Devaniti/D3d12infoGUI/actions/workflows/CI.yml)

D3d12infoGUI
============

D3d12infoGUI is a GUI for [D3d12info](https://github.com/sawickiap/D3d12info) and a GPU hardware database

You can submit new reports to the database via GUI, or browse existing entries on the [database website](https://d3d12infodb.boolka.dev/)

# GUI Usage

1. Download latest release from [Releases](https://github.com/Devaniti/D3d12infoGUI/releases)
2. Extract all files
3. Run GUI.exe

Upon running it will generate webpage with the report and open it in default app.

Report will include all GPUs in your system, as well as "Microsoft Basic Render Driver".

If you have developer mode enabled in windows, it will also have an option to switch between info collected with Release Agility SDK and preview one.

After opening report, you will be able to submit your generated report to the [database](https://d3d12infodb.boolka.dev/).

After submitting report (or in case database already has matching report), you have an option to open said report online. You can then share link to that report to be viewed on another computer.

You can also force disable submission to an online database by setting "D3D12INFOGUI_DISABLE_SUBMISSIONS" to "1". That ensures that you can't accidentally submit to the database.

# Command line options

```
-l --licenses - Shows open source licenses
-h --help     - Shows this usage info
```

# Building GUI

## Prerequisites

* Cmake 3.22 or later
* Python 3
* Node.js
  * Used to pack the web page embedded in GUI. npm dependencies are installed automatically during the build
* Visual Studio 2022 with C++ development components installed
  * Other Generators or older versions of Visual Studio may work, but are not tested
* Vulkan SDK (optional)
  * Optional dependency of [D3d12info](https://github.com/sawickiap/D3d12info)
 
## How to build

In the repository root:
1. Initialize git submodules 
```
git submodule update --init --recursive
```
2. Configure Cmake project
```
cmake -S source -B build
```
3. Build generated project
```
cmake --build build -j
```
After build, artifacts will be in the `build/bin/{Configuration}` folder

By default, D3d12info will be built from sources and embedded in GUI
You can configure this behavior via following Cmake parameters:

* EMBED_D3D12INFO = <ON/OFF>
  * Whether to embed D3d12info or run D3d12info located in the working directory
  * D3d12info will still be built and placed in the same directory as GUI binary even if you decide not to embed it
  * On by default
* D3D12INFO_PATH
  * Specifies custom path to D3d12info binaries to embed
  * Only has effect when EMBED_D3D12INFO=ON
  * If it's non-empty string, D3d12info build may be skipped
  * Empty string by default

If you are building D3d12info as part of D3d12infoGUI build, make sure to check [D3d12info build instructions](https://github.com/sawickiap/D3d12info?tab=readme-ov-file#building)

# AI Agent skill

The skill is located in [`plugins/d3d12infodb`](plugins/d3d12infodb/README.md). It lets AI agents answer questions about D3D12 feature support and market share of GPUs, using data from the database.

Scripts:
* `source/frontend/generate-skill-data.ps1` - regenerates skill files that are based on the website sources. Run it after changing feature lists, property names, value mappings, architecture classification, release dates or Steam market share data
* `build_scripts/package_skill.ps1` - packages the skill into `package/skill/D3d12infoDB-skill.zip`
* `build_scripts/upload_skill.ps1` - packages the skill and uploads the `.zip` to the root of the storage bucket

# Running website

1. Build the website (requires Node.js). In the `{REPO_ROOT}/source/frontend` folder:
```
npm ci
npm run build-website
```
2. Host the generated `{REPO_ROOT}/source/website` folder as a static website

Database service is hosted separately from the website, and doesn't necessarily need to run on same machine

Note that URLs of database service and website are hardcoded in source code

## Running website for development

In the `{REPO_ROOT}/source/frontend` folder:
```
npm ci
npm run serve-website
```
This starts webpack development server at http://localhost:8080. It rebuilds the website and reloads the page when sources change. Files are served from memory, so `{REPO_ROOT}/source/website` folder is not updated

# Running database service

## Prerequisites

* Node.js v21
  * Older versions may work, but are not tested

## Running the service

In the `{REPO_ROOT}/source/db-server` folder:
1. Install npm dependencies
```
npm install
```
2. (Optional) Specify path to SSL key and certificate to enable HTTPS
```
# For Linux
export SSLKey=/path/to/keys/privkey.pem
export SSLCert=/path/to/keys/fullchain.pem
```
```
rem For Windows
set SSLKEY=C:\path\to\keys\privkey.pem
set SSLCert=C:\path\to\keys\fullchain.pem
```
3. Specify S3 compatible storage bucket used to publish reports (e.g. Cloudflare R2, AWS S3, MinIO). It is required, service won't start without it.
```
# For Linux
# S3 API endpoint, e.g. https://<account ID>.r2.cloudflarestorage.com for Cloudflare R2
export S3Endpoint=<endpoint URL>
export S3Bucket=<bucket name>
export S3AccessKeyID=<access key ID>
export S3SecretAccessKey=<secret access key>
# Optional, "auto" by default
export S3Region=<region>
# Optional, set to 1 to use path style bucket addressing (e.g. for MinIO)
export S3ForcePathStyle=1
```
Reports are published to the bucket as brotli compressed chunks (`chunks/{FirstID}-{LastID}.{Revision}.json`), single report files (`reports/{ID}.json`), and list of current chunk revisions (`chunks.json`). Chunks and reports are immutable and cached long term, `chunks.json` is cached for 5 minutes. The website reads reports only from the bucket, database service only handles submissions and removals.

Bucket requirements:
* Publicly readable via the storage URL hardcoded in the frontend
* CORS allowing GET requests from the website (and also from localhost for development)
* Objects served with their stored `Content-Encoding: br` header
* ETag of uploaded objects is MD5 of their content (true for most S3 compatible services without server side encryption with custom keys)

4. Run the service
```
node main.js
```
While node process is running, database service is available

It is recommended to wrap it into system service to startup/restart on error automatically (e.g. with systemd on Linux)
