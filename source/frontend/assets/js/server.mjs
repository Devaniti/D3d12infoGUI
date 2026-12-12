import ReportContainer from './report_container.mjs';
import * as Constants from "./constants.mjs"

function PrepareReportInternal(prefix, obj, filter) {
    let result = {}
    for (const property in obj) {
        if (typeof obj[property] === 'object' && !Array.isArray(obj[property])) {
            let subResult = PrepareReportInternal(`${prefix}${property}.`, obj[property], filter)
            if (Object.keys(subResult).length > 0) {
                result[property] = subResult;
            }
        } else {
            if (filter(`${prefix}${property}`)) {
                result[property] = obj[property];
            }
        }
    }
    return result
}

function PrepareReport(header, report, filter) {
    const mergedObject = { ...header, ...report };
    const filteredReport = PrepareReportInternal("", mergedObject, filter)
    return JSON.stringify(filteredReport)
}

function PrivacyFilter(property) {
    let propertyLower = property.toLowerCase()
    if (propertyLower.includes("uuid") || propertyLower.includes("luid")) {
        return false
    }
    return true
}

function IsSubmittedFilter(property) {
    switch (property) {
        case "Header.Version":
        case "Header.Using preview Agility SDK":
        case "SystemInfo.OS Info.Windows version":
        case "SystemInfo.D3D12EnableExperimentalFeatures":
        case "DXGI_ADAPTER_DESC3.Description":
        case "DXGI_ADAPTER_DESC3.VendorId":
        case "DXGI_ADAPTER_DESC3.DeviceId":
        case "DXGI_ADAPTER_DESC3.SubSysId":
        case "DXGI_ADAPTER_DESC3.Revision":
        case "DXGI_ADAPTER_DESC3.DedicatedVideoMemory":
        case "CheckInterfaceSupport.UMDVersion":
            return true
        default:
            return false
    }
}

export function SubmitReport(header, adapter, onSuccess, onFailure) {
    let xhr = new XMLHttpRequest()
    xhr.open("POST", Constants.APIAddress + "/post_submission")
    xhr.setRequestHeader("Content-Type", "application/json")
    xhr.onreadystatechange = () => {
        if (xhr.readyState != 4)
            return;

        if (xhr.status == 200) {
            if (onSuccess != null)
                onSuccess(xhr.responseText)
        }
        else {
            if (onFailure != null)
                onFailure(xhr.responseText)
        }
    }
    xhr.send(PrepareReport(header.GetOriginalReport(), adapter.GetOriginalReport(), PrivacyFilter))
}

export function IsSubmitted(header, adapter, callback) {
    let xhr = new XMLHttpRequest()
    xhr.open("POST", Constants.APIAddress + "/is_submitted")
    xhr.setRequestHeader("Content-Type", "application/json")
    xhr.onloadend = () => {
        if (xhr.status == 200) {
            callback(Number(xhr.responseText))
        }
        else if (xhr.status == 204) {
            callback(-1) // Mark not yet submitted
        }
        else {
            callback(-5) // Mark failed to query database
        }
    }

    xhr.send(PrepareReport(header.GetOriginalReport(), adapter.GetOriginalReport(), IsSubmittedFilter))
}

async function FetchJSON(url) {
    const response = await fetch(url)
    if (!response.ok) {
        throw new Error(`Failed to fetch ${url}: ${response.status}`)
    }
    return response.json()
}

async function FetchReport(id) {
    const response = await fetch(`${Constants.StorageAddress}/reports/${Number(id)}.json`)
    if (response.status == 404 || response.status == 403) {
        return null
    }
    if (!response.ok) {
        throw new Error(`Failed to fetch report ${id}: ${response.status}`)
    }
    return response.json()
}

export function GetAllSubmissions(onSuccess) {
    (async () => {
        // chunks.json is refreshed every few minutes, chunk URLs are immutable and cached long term
        const chunkList = await FetchJSON(Constants.StorageAddress + "/chunks.json")

        const chunks = await Promise.all(chunkList.map(chunk =>
            FetchJSON(`${Constants.StorageAddress}/chunks/${chunk.First}-${chunk.Last}.${chunk.Revision}.json`)))

        onSuccess(chunks.flat().map(e => new ReportContainer(e)))
    })().catch(e => console.error(e))
}

export function GetTwoSubmissions(ids, onSuccess) {
    if (ids.length != 2)
    {
        return;
    }
    // Same order and deduplication as previous SQL "WHERE ID IN (?,?)" query
    const uniqueIDs = [...new Set(ids.map(Number))].sort((a, b) => a - b)
    Promise.all(uniqueIDs.map(FetchReport)).then(reports => {
        onSuccess(reports.filter(e => e != null).map(e => new ReportContainer(e)))
    }).catch(e => console.error(e))
}

export function GetSubmission(id, onSuccess) {
    FetchReport(id).then(report => {
        onSuccess(report == null ? [] : [new ReportContainer(report)])
    }).catch(e => console.error(e))
}
