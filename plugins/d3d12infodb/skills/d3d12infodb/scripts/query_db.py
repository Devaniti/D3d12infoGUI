#!/usr/bin/env python3
"""Query D3d12infoDB: per GPU architecture support of D3D12 features, with market share.

Usage:
    python query_db.py features PROPERTY [PROPERTY ...] [--json] [--db PATH]
    python query_db.py gpus SEARCH [--property PROPERTY ...] [--json] [--db PATH]

PROPERTY is an internal property name from references/properties.md
(e.g. D3D12_FEATURE_DATA_D3D12_OPTIONS7.MeshShaderTier), or a format support query
"format:<DXGI_FORMAT name or id>:<capability>" (see references/formats.md).

Requires the database downloaded by download_db.py (default location is shared by both scripts).

`features` reproduces the website's Architecture Table and Can I Use page logic:
  1. Filter out reports that don't represent real retail GPUs (report_filter_reason)
  2. Classify each report into a GPU architecture (classify_report)
  3. For each architecture pick the report with the newest driver (is_report_newer)
  4. Take the property value from that report (get_feature_value, includes website overrides)
  5. Sum Steam Hardware Survey market share of architectures per value and print
     "value X or higher" cumulative shares; the remainder is "Unknown".
     Text values have no order, so they get the share of each exact value instead (unlike the website)
Features that are always supported (ALWAYS_SUPPORTED_FEATURES) only get a short note instead of steps 3-5.

The logic is ported from the website sources (source/frontend/assets/js in the D3d12infoGUI repo).
Comments "Keep in sync with ..." point to the original code.

Only uses the Python standard library. Makes no network requests.
"""

import argparse
import difflib
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DATA_PATH = os.path.join(SCRIPT_DIR, "..", "data", "skill_data.json")

VENDOR_ORDER = ["Microsoft", "AMD", "Nvidia", "Intel", "Qualcomm", "Moore Threads"]

RAYTRACING_TIER = "D3D12_FEATURE_DATA_D3D12_OPTIONS5.RaytracingTier"
MESH_SHADER_TIER = "D3D12_FEATURE_DATA_D3D12_OPTIONS7.MeshShaderTier"
GPU_UPLOAD_HEAP = "D3D12_FEATURE_DATA_D3D12_OPTIONS16.GPUUploadHeapSupported"

# Support of these doesn't depend on GPU or driver, so only the note is printed instead of statistics.
# Keep in sync with NeedShowTable and feature notes in website_can_i_use.mjs
ALWAYS_SUPPORTED_FEATURES = {
    "D3D12_FEATURE_DATA_BYTECODE_BYPASS_HASH_SUPPORTED.Supported":
        "Always supported starting with Agility SDK 1.615.0, independently of GPU or driver.",
    "D3D12_FEATURE_DATA_D3D12_OPTIONS19.RasterizerDesc2Supported":
        "Always supported starting with Agility SDK 1.610.0, independently of GPU or driver.",
    "D3D12_FEATURE_DATA_D3D12_OPTIONS18.RenderPassesValid":
        "Always supported starting with Agility SDK 1.610.0, independently of GPU or driver.",
    "D3D12_FEATURE_DATA_ROOT_SIGNATURE.HighestVersion":
        "Root Signature 1.2 is always supported starting with Agility SDK 1.610.0, independently of GPU or driver.",
    "D3D12_FEATURE_DATA_D3D12_OPTIONS1.ExpandedComputeResourceStates":
        "Always supported starting with Windows 10 version 1607 (all currently supported Windows versions are newer), independently of GPU or driver.",
    "D3D12_FEATURE_DATA_D3D12_OPTIONS8.UnalignedBlockTexturesSupported":
        "Always supported when using the Agility SDK, independently of GPU or driver.",
}


def default_data_dir():
    """Per-user cache directory. Keep in sync with default_data_dir in download_db.py"""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "d3d12infodb")


class UsageError(Exception):
    pass


# ---------------------------------------------------------------------------
# Report flattening. Keep in sync with ReportContainer in report_container.mjs
# ---------------------------------------------------------------------------

def js_string(value):
    """String conversion as done by JS Array.join"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def flatten_report(report, rename_list):
    fields = {}

    def flatten(obj, prefix):
        if prefix == "Formats":
            return  # Formats are handled separately
        if isinstance(obj, dict):
            for key, value in obj.items():
                flatten(value, prefix + "." + key if prefix else key)
        elif isinstance(obj, list):
            if all(not isinstance(e, (dict, list)) and e is not None for e in obj):
                fields[prefix] = ", ".join(js_string(e) for e in obj)
            else:
                for i, e in enumerate(obj):
                    flatten(e, "{}[{}]".format(prefix, i))
        elif obj is None:
            return  # typeof null == "object" in JS, so null values produce no fields
        elif isinstance(obj, bool):
            fields[prefix] = int(obj)
        else:
            fields[prefix] = obj

    flatten(report, "")

    result = {}
    for name, value in fields.items():
        if name.startswith("NvPhysicalGpuHandle.NvAPI_GPU_NVLINK_"):
            continue
        result[rename_list.get(name, name)] = value

    impl = "NvPhysicalGpuHandle.NvAPI_GPU_GetArchInfo - NV_GPU_ARCH_INFO::implementation_id"
    arch = "NvPhysicalGpuHandle.NvAPI_GPU_GetArchInfo - NV_GPU_ARCH_INFO::architecture_id"
    if impl in result and arch in result:
        result[impl] = result[impl] + result[arch]
    return result


# ---------------------------------------------------------------------------
# Value formatting. Keep in sync with MakeHumanReadable/MakeHumanReadableShort in properties.mjs
# ---------------------------------------------------------------------------

def decode_version64(value):
    a = int(value)
    return "{}.{}.{}.{}".format((a >> 48) & 65535, (a >> 32) & 65535, (a >> 16) & 65535, a & 65535)


def decode_vendor_id(value, vendor_ids):
    value = int(value)
    if value <= 0xFFFF:
        decoded = "0x{:04x}".format(value)
    else:
        chars = [value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF, (value >> 24) & 0xFF]
        if not all(ord("A") <= c <= ord("Z") or ord("0") <= c <= ord("9") for c in chars):
            return "Invalid (0x{:x})".format(value)
        decoded = "".join(chr(c) for c in chars)
    if decoded in vendor_ids:
        return "{} ({})".format(vendor_ids[decoded], decoded)
    return "Unknown ({})".format(decoded)


def remove_array_index(name):
    return re.sub(r"\[\d+\]", "", name)


def emoji_to_text(text):
    return text.replace("✅", "yes").replace("❌", "no").replace("❓", "unknown")


def describe_value(data, prop, value):
    """Short human readable name of a value, or None if raw value is already readable"""
    if value is None:
        return None
    if prop.startswith("format:"):
        return "yes" if value else "no"
    name = remove_array_index(prop)
    key = js_string(value)
    for table in ("EnumMappingsShort", "EnumMappings"):
        mapping = data[table].get(name)
        if mapping is not None:
            return emoji_to_text(mapping.get(key, "Unknown({})".format(key)))
    for table in ("BitFlagsMappingsShort", "BitFlagsMappings"):
        mapping = data[table].get(name)
        if mapping is not None:
            try:
                bits = int(value)
            except (TypeError, ValueError):
                return None
            names = []
            i = 1
            while i <= bits:
                if bits & i:
                    names.append(mapping.get(str(i), "Unknown({})".format(i)))
                i <<= 1
            if not names:
                names.append(mapping.get("0", "none"))
            return emoji_to_text(", ".join(names))
    if name == "CheckInterfaceSupport.UMDVersion":
        return decode_version64(value)
    if name in ("DXGI_ADAPTER_DESC3.VendorId", "AGSDeviceInfo.vendorId"):
        return decode_vendor_id(value, data["VendorIDs"])
    return None


def format_value(data, prop, value):
    if value is None:
        return "unknown (no data)"
    name = describe_value(data, prop, value)
    if name is None or name == js_string(value):
        return js_string(value) or "(empty)"
    return "{} ({})".format(js_string(value), name)


def format_share(share):
    if not share:
        return "~0%"
    return "{:.2f}%".format(share * 100.0)


# ---------------------------------------------------------------------------
# Architecture classification. Keep in sync with arch_classifier.mjs
# ---------------------------------------------------------------------------

def get_path(report, *keys):
    obj = report
    for key in keys:
        if not isinstance(obj, dict) or key not in obj:
            return None
        obj = obj[key]
    return obj


def report_filter_reason(report, data):
    """Keep in sync with ReportFilter in arch_classifier.mjs. Returns None if report is used."""
    if get_path(report, "Header", "Using preview Agility SDK"):
        return "preview Agility SDK"
    if get_path(report, "TranslationLayerDetection", "ID3D12DXVKInteropDevice") is not None:
        return "translation layer (vkd3d-proton)"
    if get_path(report, "SystemInfo", "TranslationLayerDetection", "wine_get_version") is not None:
        return "translation layer (Wine)"
    if get_path(report, "CheckInterfaceSupport", "UMDVersion") in data["_PreviewDriverVersionsSet"]:
        return "preview driver"
    if (get_path(report, "AGSDeviceInfo", "asicFamily") == 8 and get_path(report, "AGSDeviceInfo", "numWGPs") == 1
            and get_path(report, "D3D12_FEATURE_DATA_D3D12_OPTIONS7", "MeshShaderTier") == 0):
        return "RDNA2 iGPU with 1 WGP (no mesh shaders, unlike other RDNA2)"
    if get_path(report, "DXGI_ADAPTER_DESC3", "Description") == "Microsoft Basic Render Driver":
        umd = int(get_path(report, "CheckInterfaceSupport", "UMDVersion"))
        major = (umd >> 48) & 65535
        minor = (umd >> 32) & 65535
        # OS WARP drivers are 6.x.x.x/10.x.x.x, preview nuget packages are 1.65535.x.x
        if major != 1 or minor == 65535:
            return "WARP that isn't a retail nuget package"
    return None


def classify_report(report, data):
    """Keep in sync with ClassifyReport in arch_classifier.mjs. Returns (vendor, arch) or (None, None)."""
    classifier = data["Classifier"]
    desc = report["DXGI_ADAPTER_DESC3"]
    description = desc.get("Description", "")
    vendor_id = decode_vendor_id(desc.get("VendorId", 0), data["VendorIDs"])
    ags = report.get("AGSDeviceInfo")
    nv = report.get("NvPhysicalGpuHandle")
    nv_arch_key = "NvAPI_GPU_GetArchInfo - NV_GPU_ARCH_INFO::architecture_id"

    if description == "Microsoft Basic Render Driver":
        return "Microsoft", "WARP"
    elif isinstance(ags, dict) and ags.get("asicFamily") is not None:
        family = ags["asicFamily"]
        if family != 0:
            archs = classifier["AMDArchitectures"]
            arch = archs[family] if isinstance(family, int) and 0 <= family < len(archs) else None
            return "AMD", arch or "Arch ID {}".format(family)
        device_id = str(desc.get("DeviceId"))
        if device_id in classifier["AMDDeviceIDMappings"]:
            return "AMD", classifier["AMDDeviceIDMappings"][device_id]
        return None, None
    elif vendor_id.startswith("Intel"):
        arch = classifier["IntelDeviceIdHighBits"].get(str(int(desc.get("DeviceId", 0)) & 0xFF00))
        return ("Intel", arch) if arch else (None, None)
    elif isinstance(nv, dict) and nv.get(nv_arch_key):
        arch_id = nv[nv_arch_key]
        arch = classifier["NvidiaArchitectures"].get(str(arch_id)) or "Arch ID {}".format(arch_id)
        if arch == "Turing":
            gpu_id = nv.get("NvAPI_GPU_GetArchInfo - NV_GPU_ARCH_INFO::implementation_id")
            arch = "Turing 16" if gpu_id in (7, 8) else "Turing 20"  # TU116 or TU117 are Turing 16
        if arch in ("Kepler2", "Kepler1"):
            arch = "Kepler"
        elif arch == "Fermi2":
            arch = "Fermi"
        elif arch == "Volta1":
            arch = "Volta"
        return "Nvidia", arch
    elif vendor_id.startswith("NVIDIA"):
        arch = classifier["NvidiaArchByName"].get(description)
        return ("Nvidia", arch) if arch else (None, None)
    elif vendor_id.startswith("Qualcomm"):
        arch = None
        if re.search(r"Snapdragon\(R\) X (Plus)|(Elite) - X1.*", description):
            arch = "X1"
        if re.search(r"Qualcomm\(R\) Adreno\(TM\) X1.*", description):
            arch = "X1"
        if re.search(r"Qualcomm\(R\) Adreno\(TM\) X2.*", description):
            arch = "X2"
        elif "8cx" in description:
            arch = description[description.find("8cx"):].replace("Gen ", "", 1)
        return ("Qualcomm", arch) if arch else (None, None)
    elif vendor_id.startswith("Moore Threads"):
        if description == "Moore Threads MTT S80":
            return "Moore Threads", "S80"
        return None, None
    return None, None


def is_report_newer(lhs, rhs):
    """Keep in sync with IsReportNewer in arch_classifier.mjs"""
    if rhs is None:
        return True
    lhs_umd = lhs["CheckInterfaceSupport"]["UMDVersion"]
    rhs_umd = rhs["CheckInterfaceSupport"]["UMDVersion"]
    if lhs_umd != rhs_umd:
        return int(lhs_umd) > int(rhs_umd)
    if lhs["Header"]["Version"] != rhs["Header"]["Version"]:
        return lhs["Header"]["Version"] > rhs["Header"]["Version"]  # String comparison, same as JS
    return lhs["ID"] > rhs["ID"]


def release_year(data, arch):
    return int(data["ArchReleaseDates"].get(arch, 9999))


class Database:
    def __init__(self, reports, data):
        self.reports = reports
        self.data = data
        self.archs_per_vendor = {vendor: [] for vendor in VENDOR_ORDER}
        self.vendor_of_arch = {}
        self.reports_per_arch = {}
        self.newest_report_per_arch = {}
        self.unclassified = []
        self._flat_cache = {}

        # Keep in sync with ClassifyReports in arch_classifier.mjs
        for report in reports:
            if report_filter_reason(report, data) is not None:
                continue
            vendor, arch = classify_report(report, data)
            if arch is None:
                self.unclassified.append(report)
                continue
            if arch not in self.vendor_of_arch:
                self.vendor_of_arch[arch] = vendor
                self.archs_per_vendor[vendor].append(arch)
            self.reports_per_arch.setdefault(arch, []).append(report)

        for arch, arch_reports in self.reports_per_arch.items():
            newest = None
            for r in arch_reports:
                if is_report_newer(r, newest):
                    newest = r
            self.newest_report_per_arch[arch] = newest

        for vendor in VENDOR_ORDER:
            if vendor == "Microsoft":
                continue  # Not sorted on the website
            self.archs_per_vendor[vendor].sort(key=lambda a: (release_year(data, a), a.lower(), a))

    def flat(self, report):
        key = id(report)
        if key not in self._flat_cache:
            self._flat_cache[key] = flatten_report(report, self.data["RenameList"])
        return self._flat_cache[key]

    def ordered_archs(self):
        for vendor in VENDOR_ORDER:
            for arch in self.archs_per_vendor[vendor]:
                yield vendor, arch


# ---------------------------------------------------------------------------
# Property resolution
# ---------------------------------------------------------------------------

def parse_format_query(data, prop):
    parts = prop.split(":", 2)
    if len(parts) != 3:
        raise UsageError("Format query must look like format:<DXGI_FORMAT name or id>:<capability>, got: " + prop)
    _, format_text, capability_text = parts
    format_text = format_text.strip()
    format_id = None
    if format_text.isdigit():
        if format_text in data["DXGI_FORMAT"]:
            format_id = format_text
    else:
        wanted = format_text.upper()
        if not wanted.startswith("DXGI_FORMAT_"):
            wanted = "DXGI_FORMAT_" + wanted
        for fid, name in data["DXGI_FORMAT"].items():
            if name == wanted:
                format_id = fid
                break
    if format_id is None:
        names = list(data["DXGI_FORMAT"].values())
        suggestions = difflib.get_close_matches(format_text.upper(), names, n=5, cutoff=0.5)
        raise UsageError("Unknown format: {}. Closest matches: {}".format(format_text, ", ".join(suggestions) or "none"))

    capability = None
    for cap in data["FormatCapabilities"]:
        if cap["Name"].lower() == capability_text.strip().lower():
            capability = cap
            break
    if capability is None:
        names = [cap["Name"] for cap in data["FormatCapabilities"]]
        raise UsageError("Unknown format capability: {}. Valid capabilities: {}".format(capability_text, ", ".join(names)))

    required = data["FormatRequiredSupport"].get(format_id)
    is_required = bool(required) and bool(
        (capability["Support1"] and required["Support1"] & capability["Support1"]) or
        (capability["Support2"] and required["Support2"] & capability["Support2"]))
    canonical = "format:{}:{}".format(data["DXGI_FORMAT"][format_id], capability["Name"])
    return canonical, {"format_id": format_id, "capability": capability, "required": is_required}


def resolve_property(db, prop):
    """Returns (canonical property name, format info or None). Raises UsageError with suggestions."""
    data = db.data
    if prop.lower().startswith("format:"):
        return parse_format_query(data, prop)

    known = set(data["KnownProperties"]) | set(data["KnownSubProperties"])
    seen = set()
    for report in db.newest_report_per_arch.values():
        seen.update(db.flat(report).keys())
    if prop in seen or remove_array_index(prop) in known:
        return prop, None

    candidates = sorted(known | seen)
    lower_map = {}
    for c in candidates:
        lower_map.setdefault(c.lower(), []).append(c)
    if len(lower_map.get(prop.lower(), [])) == 1:
        return lower_map[prop.lower()][0], None

    suggestions = difflib.get_close_matches(prop, candidates, n=8, cutoff=0.6)
    last = prop.split(".")[-1].lower()
    if last:
        suggestions += [c for c in candidates if c.split(".")[-1].lower() == last and c not in suggestions]
    raise UsageError("Unknown property: {}\nClosest matches: {}\nSearch references/properties.md for the right name.".format(
        prop, ", ".join(suggestions[:12]) or "none"))


def any_report_has_gpu_upload_heap(reports):
    """GPU Upload Heap support depends on BIOS settings and Windows version, so one report having it is enough"""
    return any(get_path(r, "D3D12_FEATURE_DATA_D3D12_OPTIONS16", "GPUUploadHeapSupported") for r in reports)


def get_feature_value(db, prop, format_info, arch, report):
    """Keep in sync with GetFeatureValue in website_can_i_use.mjs"""
    if format_info is not None:
        # Same as Table_R9G9B9E5_RTV_UAV in website_feature_table.mjs
        fmt = (report.get("Formats") or {}).get(format_info["format_id"])
        if fmt is None:
            return None
        cap = format_info["capability"]
        return 1 if ((fmt.get("Support1", 0) & cap["Support1"]) or (fmt.get("Support2", 0) & cap["Support2"])) else 0

    # Pascal and Turing 16 only have emulated raytracing support, shown as unsupported
    if prop == RAYTRACING_TIER and arch in ("Pascal", "Turing 16"):
        return 0
    # RDNA2 iGPUs with 1 WGP don't have mesh shaders, the rest of RDNA2 does
    if prop == MESH_SHADER_TIER and arch == "RDNA2":
        return 10
    if prop == GPU_UPLOAD_HEAP and any_report_has_gpu_upload_heap(db.reports_per_arch[arch]):
        return 1
    return db.flat(report).get(prop)


# ---------------------------------------------------------------------------
# Support statistics. Keep in sync with website_can_i_use.mjs
# ---------------------------------------------------------------------------

def value_sort_key(value):
    """JS sorts undefined last and compares the rest with Number(a) - Number(b)"""
    if value is None:
        return (2, 0, "")
    try:
        return (0, float(value), "")
    except (TypeError, ValueError):
        return (1, 0, js_string(value))


def is_less(a, b):
    try:
        return float(a) < float(b)
    except (TypeError, ValueError):
        return js_string(a) < js_string(b)


def is_text_value(value):
    if value is None:
        return False
    try:
        float(value)
        return False
    except (TypeError, ValueError):
        return True


def market_share(db, arch):
    return db.data["ArchStats"].get(arch, 0.0)


def analyze_property(db, prop):
    data = db.data
    canonical, format_info = resolve_property(db, prop)
    name = remove_array_index(canonical)
    result = {
        "property": canonical,
        "display_name": data["FeatureShortNames"].get(name) or data["PropertyHumanReadableNames"].get(name),
        "always_supported": canonical in ALWAYS_SUPPORTED_FEATURES,
    }
    if result["always_supported"]:
        # No Can I Use link, the page has nothing except the same note
        result["note"] = ALWAYS_SUPPORTED_FEATURES[canonical]
        return result
    result["can_i_use_url"] = "{}/CanIUse.html?q={}".format(data["WebsiteAddress"], canonical) if canonical in data["PureFeatureList"] else None

    values = {}
    for vendor, arch in db.ordered_archs():
        values[arch] = get_feature_value(db, canonical, format_info, arch, db.newest_report_per_arch[arch])

    # Same as UniqueValues/CreateSupportPercentageTable
    share_per_value = {}
    for arch, value in values.items():
        key = js_string(value) if value is not None else None
        share_per_value[key] = share_per_value.get(key, 0.0) + market_share(db, arch)
    unique_values = []
    for value in values.values():
        if not any(value == v and type(value) == type(v) for v in unique_values):
            unique_values.append(value)
    unique_values.sort(key=value_sort_key)
    is_text = any(is_text_value(v) for v in unique_values)

    support = []
    accumulated = 0.0
    for value in reversed(unique_values):
        if value is None:
            continue
        share = share_per_value[js_string(value)]
        accumulated += share
        support.append({
            "value": value,
            "value_name": describe_value(data, canonical, value),
            "share" if is_text else "share_value_or_higher": share if is_text else accumulated,
        })
    if is_text:
        support.sort(key=lambda s: -s["share"])

    # Breakdown of the "Unknown" share, the website only shows the total
    archs_in_db = set(values.keys())
    unknown_breakdown = {
        "steam_unknown_architecture": data["ArchStats"].get("Unknown", 0.0),
        "not_covered_by_market_share_data": max(0.0, 1.0 - sum(data["ArchStats"].values())),
        "architectures_without_reports": {a: s for a, s in data["ArchStats"].items() if a != "Unknown" and a not in archs_in_db},
        "architectures_without_value": {a: market_share(db, a) for a, v in values.items() if v is None},
    }

    # Same as GetVendorsOutOfOrder, except that text values have no order
    out_of_order = []
    for vendor in ([] if is_text else VENDOR_ORDER):
        prev = None
        for arch in db.archs_per_vendor[vendor]:
            value = values[arch]
            if value is None:
                continue
            if prev is not None and is_less(value, prev):
                out_of_order.append(vendor)
                break
            prev = value

    result.update({
        "values": values,
        "support": support,
        "unknown_share": 1.0 - accumulated,
        "unknown_breakdown": unknown_breakdown,
        "out_of_order_vendors": out_of_order,
        "is_bit_flags": name in data["BitFlagsMappings"] or name in data["BitFlagsMappingsShort"],
        "is_text": is_text,
    })
    if format_info is not None:
        result["format_capability_required_by_fl_12_0"] = format_info["required"]
    return result


def example_gpus(db, arch, count=3):
    counts = {}
    for r in db.reports_per_arch[arch]:
        name = r["DXGI_ADAPTER_DESC3"].get("Description", "")
        counts[name] = counts.get(name, 0) + 1
    return [name for name, _ in sorted(counts.items(), key=lambda e: -e[1])[:count]]


def arch_info(db, vendor, arch):
    data = db.data
    report = db.newest_report_per_arch[arch]
    year = data["ArchReleaseDates"].get(arch)
    return {
        "vendor": vendor,
        "arch": arch,
        "release_year": None if arch == "WARP" else (int(year) if year else None),
        "market_share": None if arch == "WARP" else market_share(db, arch),
        "report_id": report["ID"],
        "report_url": "{}/ID.html?ID={}".format(data["WebsiteAddress"], report["ID"]),
        "driver_version": decode_version64(report["CheckInterfaceSupport"]["UMDVersion"]),
        "d3d12info_version": report["Header"].get("Version"),
        "example_gpus": example_gpus(db, arch),
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def md_escape(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def md_table(headers, rows):
    lines = ["| " + " | ".join(md_escape(h) for h in headers) + " |", "|" + "---|" * len(headers)]
    for row in rows:
        lines.append("| " + " | ".join(md_escape(c) for c in row) + " |")
    return "\n".join(lines)


def database_summary(db):
    return {
        "total_reports": len(db.reports),
        "latest_report_id": max((r.get("ID", 0) for r in db.reports), default=0),
        "reports_used": sum(len(v) for v in db.reports_per_arch.values()),
        "architectures": len(db.newest_report_per_arch),
    }


def command_features(db, props, as_json):
    data = db.data
    results = [analyze_property(db, p) for p in props]
    # Always supported features have no per-architecture values
    table_results = [res for res in results if not res["always_supported"]]
    archs = [arch_info(db, vendor, arch) for vendor, arch in db.ordered_archs()] if table_results else []

    if as_json:
        out = {
            "database": database_summary(db),
            "architectures": [],
            "properties": [],
        }
        for info in archs:
            entry = dict(info)
            entry["values"] = {}
            for res in table_results:
                value = res["values"][info["arch"]]
                entry["values"][res["property"]] = {"value": value, "value_name": describe_value(data, res["property"], value)}
            out["architectures"].append(entry)
        for res in results:
            res = dict(res)
            res.pop("values", None)
            out["properties"].append(res)
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return

    lines = []
    if table_results:
        lines.append("# D3d12infoDB support data")
        lines.append("")
        summary = database_summary(db)
        lines.append("Database: {total_reports} reports (latest ID {latest_report_id}); {reports_used} reports used across {architectures} GPU architectures.".format(**summary))
        lines.append("Each architecture uses the value from its report with the newest driver. Market share: Steam Hardware Survey, DirectX 12 systems.")
        lines.append("")
        lines.append("## Per-architecture values")
        lines.append("")
        headers = ["Vendor", "Arch", "Release", "Market share"]
        headers += [res["display_name"] or res["property"] for res in table_results]
        headers += ["Report used (ID, driver)", "Example GPUs"]
        rows = []
        for info in archs:
            row = [info["vendor"], info["arch"],
                   "N/A" if info["arch"] == "WARP" else (info["release_year"] or "Unknown"),
                   "N/A" if info["arch"] == "WARP" else format_share(info["market_share"])]
            for res in table_results:
                row.append(format_value(data, res["property"], res["values"][info["arch"]]))
            row += ["{} ({})".format(info["report_id"], info["driver_version"]), "; ".join(info["example_gpus"])]
            rows.append(row)
        lines.append(md_table(headers, rows))
        lines.append("")

    for res in results:
        title = res["property"]
        if res["display_name"]:
            title += " ({})".format(res["display_name"])
        if res["always_supported"]:
            lines.append("{}: {}".format(title, res["note"]))
            lines.append("")
            continue
        lines.append("## Support summary: " + title)
        lines.append("")
        if res.get("format_capability_required_by_fl_12_0"):
            lines.append("NOTE: Required for Feature Level 12_0, so every FL 12_0+ GPU supports it. FL 11_x GPUs may not.")
            lines.append("")
        if res["is_bit_flags"]:
            lines.append("NOTE: this is a bit flags value, so \"or higher\" is not meaningful. Use the per-architecture values instead.")
            lines.append("")
        if res["is_text"]:
            lines.append("NOTE: this is a text value, so shares are per exact value, not \"or higher\".")
            lines.append("")
            rows = [[format_value(data, res["property"], s["value"]), format_share(s["share"])] for s in res["support"]]
        else:
            rows = [[format_value(data, res["property"], s["value"]) + " or higher", format_share(s["share_value_or_higher"])] for s in res["support"]]
        rows.append(["Unknown", format_share(res["unknown_share"])])
        lines.append(md_table(["Value", "Share of GPUs"], rows))
        lines.append("")
        breakdown = res["unknown_breakdown"]
        parts = ["Steam survey GPUs with unknown architecture: " + format_share(breakdown["steam_unknown_architecture"]),
                 "GPUs not covered by the market share data (e.g. models too rare to be listed in the survey): " + format_share(breakdown["not_covered_by_market_share_data"])]
        if breakdown["architectures_without_reports"]:
            parts.append("architectures with no usable reports in the database: " + ", ".join(
                "{} {}".format(a, format_share(s)) for a, s in breakdown["architectures_without_reports"].items()))
        if breakdown["architectures_without_value"]:
            parts.append("architectures whose newest report lacks this property: " + ", ".join(
                "{} {}".format(a, format_share(s)) for a, s in breakdown["architectures_without_value"].items()))
        lines.append("Unknown share consists of: " + "; ".join(parts) + ".")
        if res["out_of_order_vendors"]:
            lines.append("")
            lines.append("Out of order: {} {} support that is out of order of architecture release dates (newer architecture with lower value).".format(
                ", ".join(res["out_of_order_vendors"]), "has" if len(res["out_of_order_vendors"]) == 1 else "have"))
        if res["can_i_use_url"]:
            lines.append("")
            lines.append("Website page: " + res["can_i_use_url"])
        lines.append("")
    print("\n".join(lines))


def command_gpus(db, search, props, as_json):
    data = db.data
    tokens = search.lower().split()
    resolved = [resolve_property(db, p) for p in props]

    # Generic adapter names (e.g. "AMD Radeon(TM) Graphics") are shared by different GPUs,
    # so reports are grouped by adapter name and architecture, not by name alone
    groups = {}
    for report in db.reports:
        name = report["DXGI_ADAPTER_DESC3"].get("Description", "")
        if not all(t in name.lower() for t in tokens):
            continue
        reason = report_filter_reason(report, data)
        _, arch = classify_report(report, data)
        if arch is not None and reason is not None and reason.startswith("RDNA2 iGPU with 1 WGP"):
            arch = "RDNA2 (1 WGP iGPU)"  # Different hardware capabilities from the rest of RDNA2
        groups.setdefault((name, arch), []).append((report, reason))

    results = []
    for name, arch in sorted(groups, key=lambda k: (k[0], k[1] is None, k[1] or "")):
        entries = groups[(name, arch)]
        reports = [r for r, _ in entries]
        used = [r for r, reason in entries if reason is None]
        newest = None
        for r in (used or reports):
            if is_report_newer(r, newest):
                newest = r
        statuses = []
        if arch is None:
            statuses.append("unclassified architecture")
        if not used:
            statuses.append("excluded: " + "; ".join(sorted({reason for _, reason in entries})))
        status = "; ".join(statuses) or "used"
        entry = {
            "gpu": name,
            "vendor": decode_vendor_id(newest["DXGI_ADAPTER_DESC3"].get("VendorId", 0), data["VendorIDs"]),
            "arch": arch,
            "status": status,
            "newest_report_id": newest["ID"],
            "newest_report_url": "{}/ID.html?ID={}".format(data["WebsiteAddress"], newest["ID"]),
            "newest_driver_version": decode_version64(newest["CheckInterfaceSupport"]["UMDVersion"]),
            "values": {},
        }
        for canonical, format_info in resolved:
            if format_info is not None:
                fmt = (newest.get("Formats") or {}).get(format_info["format_id"])
                cap = format_info["capability"]
                value = None if fmt is None else (1 if ((fmt.get("Support1", 0) & cap["Support1"]) or (fmt.get("Support2", 0) & cap["Support2"])) else 0)
            elif canonical == GPU_UPLOAD_HEAP and any_report_has_gpu_upload_heap(used or reports):
                value = 1
            else:
                value = db.flat(newest).get(canonical)
            entry["values"][canonical] = {"value": value, "value_name": describe_value(data, canonical, value)}
        results.append(entry)

    notes = {canonical: ALWAYS_SUPPORTED_FEATURES[canonical] for canonical, _ in resolved if canonical in ALWAYS_SUPPORTED_FEATURES}

    if as_json:
        out = {"search": search, "gpus": results}
        if notes:
            out["always_supported_notes"] = notes
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return

    lines = ["# GPUs matching \"{}\"".format(search), ""]
    if not results:
        lines.append("No GPUs found. Try a shorter search, e.g. only the model number.")
        print("\n".join(lines))
        return
    lines.append("One row per adapter name and architecture. Values come from the row's newest-driver report, preferring reports of retail GPUs, drivers and SDKs (Status says \"excluded\" if there are none); they are raw report values, without the website adjustments `features` applies. Exception: GPU upload heaps are supported if any of the row's reports has them.")
    archs_per_name = {}
    for e in results:
        if e["arch"] is not None:
            archs_per_name.setdefault(e["gpu"], set()).add(e["arch"])
    ambiguous = sorted(name for name, archs in archs_per_name.items() if len(archs) > 1)
    if ambiguous:
        lines.append("")
        lines.append("Ambiguous names (reported by different GPU architectures): " + "; ".join(ambiguous) + ". Ask the user which exact GPU/CPU they have if it matters.")
    for canonical, note in notes.items():
        lines.append("")
        lines.append("{}: {} Ignore the values below.".format(canonical, note))
    lines.append("")
    headers = ["GPU", "Vendor", "Architecture", "Status", "Newest report (ID, driver)"]
    headers += [canonical for canonical, _ in resolved]
    rows = []
    for e in results:
        row = [e["gpu"], e["vendor"], e["arch"] or "-", e["status"],
               "{} ({})".format(e["newest_report_id"], e["newest_driver_version"])]
        for canonical, _ in resolved:
            row.append(format_value(data, canonical, e["values"][canonical]["value"]))
        rows.append(row)
    lines.append(md_table(headers, rows))
    lines.append("")
    lines.append("Report page: {}/ID.html?ID=<report ID>".format(data["WebsiteAddress"]))
    print("\n".join(lines))


def load_database(db_path):
    if not os.path.exists(db_path):
        raise UsageError("Database not found at {}. Run download_db.py first.".format(db_path))
    with open(db_path, "rb") as f:
        reports = json.loads(f.read())
    with open(SKILL_DATA_PATH, "rb") as f:
        data = json.loads(f.read())
    data["_PreviewDriverVersionsSet"] = set(data["PreviewDriverVersions"])
    return Database(reports, data)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Query D3d12infoDB GPU feature support")
    parser.add_argument("--db", default=os.path.join(default_data_dir(), "reports.json"), help="Path to reports.json (default: %(default)s)")
    sub = parser.add_subparsers(dest="command")

    features = sub.add_parser("features", help="Per-architecture values and market share support summary of properties")
    features.add_argument("properties", nargs="+", help="Internal property names or format:<format>:<capability>")
    features.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    features.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    gpus = sub.add_parser("gpus", help="Search GPUs by adapter name")
    gpus.add_argument("search", help="Case insensitive search, all words must match (e.g. \"rtx 3060\")")
    gpus.add_argument("--property", action="append", default=[], help="Also show this property for each GPU (repeatable)")
    gpus.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    gpus.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return 2

    try:
        db = load_database(args.db)
        if args.command == "features":
            command_features(db, args.properties, args.json)
        else:
            command_gpus(db, args.search, args.property, args.json)
    except UsageError as e:
        print("Error: " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
