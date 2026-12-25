---
name: d3d12infodb
description: Answers questions about Direct3D 12 (D3D12/DirectX 12) GPU capability support and market share using D3d12infoDB, a database of D3d12info reports from real GPUs. Use when the user asks which GPUs or GPU architectures support a D3D12 feature, what share of PC gamers' GPUs support it, or whether a feature can be required or needs a fallback - e.g. raytracing (DXR) tiers, mesh shaders, shader model, wave/lane size, work graphs, variable rate shading, sampler feedback, enhanced barriers, GPU upload heaps, resource binding tiers, 16/64-bit shader ops, feature levels, DXGI format support, or a specific GPU's D3D12 capabilities.
compatibility: Requires Python 3.8+ (standard library only) and network access to d3d12infodbstorage.boolka.dev
---

# D3d12infoDB

D3d12infoDB (https://d3d12infodb.boolka.dev) collects D3d12info reports: D3D12 capabilities of real GPUs and drivers.
This skill downloads the database and computes, per GPU architecture, the value of any D3D12 capability together with
Steam Hardware Survey market share, the same way the website's "Architecture Table" and "Can I Use" pages do.

All paths below are relative to this skill's folder (the folder containing this file).

## Requirements

Python 3.8 or newer (standard library only) is required. If it isn't available, stop and tell the user that the skill
needs it, then offer to rerun once it is installed. Don't reproduce the scripts' logic by hand or in another language,
and don't answer from memory as if it were database data. You may still give general knowledge, clearly labeled as not
from the database.

## Network rules

- `https://d3d12infodbstorage.boolka.dev` - allowed. The bundled scripts download the database from it.
- `https://d3d12infodb.boolka.dev` (the website) - do not fetch. It is a JavaScript app, the HTML has no data. You may put
  links to it in answers (e.g. Can I Use pages and report pages printed by the scripts).
- `https://d3d12infodbapi.boolka.dev` (the API) - never access. It is for submitting reports.
- The bundled scripts follow these rules (they only access the storage domain), so they don't need to be checked against them.

If the download fails because the environment blocks network access, don't answer from memory as if it were database
data. If a database was downloaded earlier, `query_db.py` still works with it; say that it may be out of date. Otherwise
tell the user that the skill needs network access to `d3d12infodbstorage.boolka.dev` (the only domain it uses) and where
they can allow it in your environment, then offer to rerun. You may still give general knowledge, clearly labeled as not
from the database.

## Workflow

1. Download or refresh the database (cheap to rerun, only changed parts are downloaded):
   `python scripts/download_db.py`
   (use `python3` if `python` is not available; `--dir DIR` to change the data folder, default is the user cache folder)
2. Map the user's wording to internal property names. Search `references/properties.md` (and `references/formats.md` for
   texture/buffer format questions) with grep or similar, case-insensitive, for the feature name, an abbreviation or a
   keyword. Do not read these files whole, they are large. Use "Common questions" below as a starting point.
   Entries look like `### <internal name> | <display names>` followed by value meanings.
3. Query:
   - `python scripts/query_db.py features PROP [PROP ...]` - per-architecture values and "value X or higher -> % of GPUs".
     Pass several properties to see them side by side (e.g. WaveLaneCountMin and WaveLaneCountMax).
   - `python scripts/query_db.py features "format:<DXGI_FORMAT name or id>:<capability>"` - format support, e.g.
     `"format:R16G16B16A16_FLOAT:UAV Typed Load"`. Capability names are in `references/formats.md`.
   - `python scripts/query_db.py gpus "rtx 3060" [--property PROP ...]` - find GPUs by name: architecture, newest report,
     and optionally property values from that report. One row per adapter name and architecture: generic names
     like "AMD Radeon(TM) Graphics" are used by several iGPU generations, and the output lists them as ambiguous. Then
     ask which exact CPU/GPU the user has (or answer for each architecture) instead of picking one row.
   - Add `--json` for machine-readable output (e.g. when combining several properties yourself).
   - An unknown property name prints the closest matches.
4. Answer. Give the share of GPUs that support the needed value, which architectures (and example GPUs) lack it, and a
   recommendation: require the feature or implement a fallback. Mention relevant caveats from "Interpreting results".
   Link the Can I Use page when the output prints one.
   The goal is to give the user exact data from the database. Report the values as they are, don't speculate about why a
   GPU or architecture has a certain value.
   Answer in terms of GPUs, drivers and SDKs, not in terms of how the scripts work. If a feature or tier isn't supported
   by any architecture in the results, say it isn't available in retail drivers yet (e.g. "only available with the
   preview Agility SDK and preview drivers"). Don't explain report filtering unless the user asks how the numbers are
   computed.

## Common questions -> properties

- Raytracing / DXR / inline raytracing (RayQuery needs Tier 1.1): `D3D12_FEATURE_DATA_D3D12_OPTIONS5.RaytracingTier`
- Mesh shaders / amplification shaders: `D3D12_FEATURE_DATA_D3D12_OPTIONS7.MeshShaderTier`
- Shader model (SM 6.x): `D3D12_FEATURE_DATA_SHADER_MODEL.HighestShaderModel`
- Feature level: `D3D12_FEATURE_DATA_FEATURE_LEVELS.MaxSupportedFeatureLevel`
- Wave / warp / subgroup size: `D3D12_FEATURE_DATA_D3D12_OPTIONS1.WaveLaneCountMin` and `...WaveLaneCountMax`.
  A shader that requires wave size N (e.g. `[WaveSize(32)]`, SM 6.6+) runs on a GPU only if Min <= N <= Max.
  Query both and check every architecture.
- Bindless / dynamic resources: `D3D12_FEATURE_DATA_D3D12_OPTIONS.ResourceBindingTier` (+ SM 6.6 for ResourceDescriptorHeap)
- Work graphs: `D3D12_FEATURE_DATA_D3D12_OPTIONS21.WorkGraphsTier`
- Variable rate shading: `D3D12_FEATURE_DATA_D3D12_OPTIONS6.VariableShadingRateTier` (and related OPTIONS6/OPTIONS10 entries)
- Sampler feedback: `D3D12_FEATURE_DATA_D3D12_OPTIONS7.SamplerFeedbackTier`
- Enhanced barriers: `D3D12_FEATURE_DATA_D3D12_OPTIONS12.EnhancedBarriersSupported`
- GPU upload heaps / ReBAR: `D3D12_FEATURE_DATA_D3D12_OPTIONS16.GPUUploadHeapSupported`
- 16-bit shader ops: `D3D12_FEATURE_DATA_D3D12_OPTIONS4.Native16BitShaderOpsSupported`; 64-bit: `...OPTIONS1.Int64ShaderOps`,
  `...OPTIONS.DoublePrecisionFloatShaderOps`, 64-bit atomics in `...OPTIONS9`/`...OPTIONS11`
- Typed UAV loads, R9G9B9E5 render target and other format questions: `format:` queries, see `references/formats.md`

A question can need several properties (e.g. "mesh shaders with per-primitive VRS"). Query them together and combine the
per-architecture rows: a GPU supports the combination only if every needed value is met on that architecture. Add up the
market share of the architectures that pass.

## Interpreting results

- Market share comes from the Steam Hardware Survey (DirectX 12 systems). It is meant to be an underestimate but may be
  inaccurate in general, and it varies a lot between games and audiences. The Steam survey may not represent the user's
  target audience.
- Never estimate how common a GPU, architecture or driver is by counting reports in the database. Reports are submitted
  voluntarily. Use only the Steam Hardware Survey shares, which are per architecture. If asked about the share of a
  specific GPU model or driver version, say this data doesn't have it.
- "Unknown" share: GPUs with an unknown architecture in the survey, GPUs not covered by the survey data, architectures with
  no usable reports, and architectures whose newest report lacks the property (older D3d12info versions). The script
  prints the breakdown. Tell the user how large the "Unknown" share is (e.g. "supported by 85%, unknown for 7%"), don't
  count it as supported or unsupported. Let the user decide what it means for their case.
- "~0%" market share means the architecture is in the database but too rare (or too new) to be listed in the survey.
- Each architecture uses its report with the newest driver. A value can depend on the driver version, Windows version and
  Agility SDK version: some features only become available if the app uses a new enough Agility SDK, even if the GPU
  supports them.
- "Out of order" warning: a vendor has a newer architecture with a lower value than an older one. Report the
  values as they are.
- "Value or higher" summaries assume higher values mean more capability. That holds for tiers, shader models and feature
  levels, but not for bit flags (the script warns) or for values like wave lane counts - read per-architecture values then.
  Text values get the share of each exact value instead.
- WARP is Microsoft's software rasterizer. It has no market share and keeps getting updates, so release date comparisons
  with hardware GPUs aren't meaningful.

Website-specific adjustments that `features` applies (mention when relevant). `gpus` shows raw report values without
them (except for GPU upload heaps), so apply them yourself when answering from `gpus`:
- Raytracing: Nvidia Pascal and Turing 16 (GTX 16xx) cards with >= 6GB VRAM have software emulated DXR Tier 1.0, cards
  with less VRAM have none. It is too slow for practical use, so they are shown as unsupported (value 0).
- Mesh shaders: RDNA2 iGPUs with 1 WGP don't support mesh shaders. Their share is minor, so RDNA2 is shown as Tier 1
  (and those 1 WGP reports are excluded).
- GPU upload heaps: also require Resizable BAR enabled in BIOS and a new enough Windows version. `features` and `gpus`
  check all relevant reports and show the GPU or architecture as supporting it if any of them does. Report that yes/no.

Related note: Qualcomm X1 supports ray queries in hardware, but D3D12 doesn't expose it, since DXR Tier 1.0 requires
callable shaders, which X1 doesn't support.

Other caveats from the website's Feature Table:
- VRS sub-capabilities (ShadingRateImageTileSize, AdditionalShadingRatesSupported, per-primitive shading rate, sum
  combiner) only matter if `VariableShadingRateTier` > 0; most of them need VRS Tier 2.
- `D3D12_FEATURE_DATA_D3D12_OPTIONS5.SRVOnlyTiledResourceTier3` is always true when `TiledResourcesTier` >= 3, so it is
  only meaningful for lower tiers.
- `D3D12_FEATURE_DATA_D3D12_OPTIONS12.MSPrimitivesPipelineStatisticIncludesCulledPrimitives` only matters if mesh shaders
  are supported.
- R9G9B9E5: GPUs support either all or none of the render target/UAV capabilities of this format, so checking
  `format:R9G9B9E5_SHAREDEXP:Render Target` is enough for RTV/UAV use.
- Advanced Shader Delivery: supported if the report has a non-empty
  `D3D12_FEATURE_DATA_SHADERCACHE_ABI_SUPPORT.szAdapterFamily` (reports from D3d12info 3.14.0 or newer). A value containing
  "unspecified adapter family from" means the driver doesn't actually support it.

## Filtering by age, vendor or market share

The website's Feature Table page lets users hide architectures by vendor, by release year ("2010 or later" by default),
and by minimum market share. The scripts don't do this; they always cover all architectures. For questions like "we only
support GPUs released in 2018 or later", "ignore Intel", or "ignore architectures below 1% share", take the
per-architecture table (Release and Market share columns), drop the matching rows, and recompute the shares yourself.
Architectures without a known release year are treated as 9999 (always newest).

The database contains all submitted reports. When aggregating per architecture, `features` always excludes some of them
(same as the website's tables, and it can't be turned off), so that results describe retail GPUs, drivers and SDKs:
reports made with a preview Agility SDK, through translation layers (vkd3d-proton/Wine), with preview drivers, from
RDNA2 1 WGP iGPUs, and WARP versions that aren't retail nuget packages. `gpus` still lists such GPUs and says why they
are excluded.
