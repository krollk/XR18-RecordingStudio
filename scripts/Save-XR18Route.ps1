# Retain the tested XR18-only route on this EE-only PC.
$ErrorActionPreference = 'Stop'
$resultPath = Join-Path $PSScriptRoot '..\artifacts\network\xr18-route-persistent.json'
$result = [ordered]@{ status = 'starting'; destination = '192.168.0.101/32'; next_hop = '192.168.1.63'; interface_index = 10 }
try {
    $admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator access is required.' }
    $address = Get-NetIPAddress -InterfaceIndex 10 -AddressFamily IPv4 -IPAddress '192.168.1.205'
    if ($address.PrefixLength -ne 24) { throw 'EE interface changed; no route was modified.' }
    $active = @(Get-NetRoute -DestinationPrefix '192.168.0.101/32' -PolicyStore ActiveStore)
    if ($active.Count -ne 1 -or $active[0].NextHop -ne '192.168.1.63' -or $active[0].InterfaceIndex -ne 10 -or $active[0].RouteMetric -ne 5) {
        throw 'The temporary route differs from the tested configuration; leaving it unchanged.'
    }
    $saved = @(Get-NetRoute -DestinationPrefix '192.168.0.101/32' -PolicyStore PersistentStore -ErrorAction SilentlyContinue)
    if ($saved.Count) {
        if ($saved.Count -ne 1 -or $saved[0].NextHop -ne '192.168.1.63' -or $saved[0].InterfaceIndex -ne 10) {
            throw 'A different persistent route already exists; leaving it unchanged.'
        }
    } else {
        $active | Remove-NetRoute -Confirm:$false
        try {
            # Omitting PolicyStore saves to both ActiveStore and PersistentStore.
            New-NetRoute -DestinationPrefix '192.168.0.101/32' -InterfaceIndex 10 -NextHop '192.168.1.63' -RouteMetric 5 | Out-Null
        } catch {
            New-NetRoute -DestinationPrefix '192.168.0.101/32' -InterfaceIndex 10 -NextHop '192.168.1.63' -RouteMetric 5 -PolicyStore ActiveStore | Out-Null
            throw
        }
    }
    $result.active = @(Get-NetRoute -DestinationPrefix '192.168.0.101/32' -PolicyStore ActiveStore | Select-Object DestinationPrefix,NextHop,InterfaceIndex,RouteMetric)
    $result.persistent = @(Get-NetRoute -DestinationPrefix '192.168.0.101/32' -PolicyStore PersistentStore | Select-Object DestinationPrefix,NextHop,InterfaceIndex,RouteMetric)
    if (-not $result.persistent.Count) { throw 'The route was not found in PersistentStore.' }
    $result.status = 'persistent_route_saved'
} catch {
    $result.status = 'error'
    $result.error = $_.Exception.Message
} finally {
    $result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $resultPath -Encoding UTF8
}
