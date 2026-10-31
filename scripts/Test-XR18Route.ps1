# Temporary diagnostic: only 192.168.0.101 uses the Archer as its next hop.
# No persistent route, default route, firewall or adapter setting is changed.
$ErrorActionPreference = 'Stop'
$resultPath = Join-Path $PSScriptRoot '..\artifacts\network\xr18-route-test.json'
$result = [ordered]@{ status = 'starting'; destination = '192.168.0.101/32'; next_hop = '192.168.1.63'; kept = $false }
$added = $null

function Test-XR18Reply {
    $udp = [Net.Sockets.UdpClient]::new()
    try {
        $udp.Client.ReceiveTimeout = 2500
        $request = [Text.Encoding]::ASCII.GetBytes('/xinfo' + [char]0 + [char]0)
        [void]$udp.Send($request, $request.Length, '192.168.0.101', 10024)
        $peer = [Net.IPEndPoint]::new([Net.IPAddress]::Any, 0)
        $reply = $udp.Receive([ref]$peer)
        return $peer.Address.ToString() -eq '192.168.0.101' -and [Text.Encoding]::ASCII.GetString($reply).Contains('XR18-32-9B-0F')
    } catch [Net.Sockets.SocketException] {
        return $false
    } finally {
        $udp.Dispose()
    }
}

try {
    $admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'This route test requires Windows administrator access.'
    }
    $address = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress '192.168.1.205')
    if ($address.Count -ne 1 -or $address[0].PrefixLength -ne 24) {
        throw 'The expected EE Wi-Fi address changed; no route was added.'
    }
    $existing = @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '192.168.0.101/32' -ErrorAction SilentlyContinue)
    if ($existing.Count) { throw 'An XR18-specific route already exists; leaving it unchanged.' }
    $result.interface_index = $address[0].InterfaceIndex
    $result.before = Test-XR18Reply
    if ($result.before) {
        $result.status = 'already_reachable'
    } else {
        $added = New-NetRoute -DestinationPrefix '192.168.0.101/32' -InterfaceIndex $address[0].InterfaceIndex -NextHop '192.168.1.63' -RouteMetric 5 -PolicyStore ActiveStore
        $result.after = Test-XR18Reply
        if (-not $result.after) { $result.after = Test-XR18Reply }
        if ($result.after) {
            $result.kept = $true
            $result.status = 'temporary_route_working'
        } else {
            $result.status = 'route_did_not_help_removed'
        }
    }
} catch {
    $result.status = 'error'
    $result.error = $_.Exception.Message
} finally {
    if ($null -ne $added -and -not $result.kept) {
        try { $added | Remove-NetRoute -Confirm:$false -ErrorAction Stop }
        catch { $result.cleanup_error = $_.Exception.Message }
    }
    $result | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
}
