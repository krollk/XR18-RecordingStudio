# Home and road access — 26 October 2026

The Archer AX12 remains in router mode with DHCP enabled on 192.168.0.0/24. Its reserved EE-side address is 192.168.1.63. The Pi is reserved at 192.168.0.163 on Archer Ethernet and the XR18 at 192.168.0.101. These recording-LAN addresses continue working with WAN unplugged.

| Service | Archer LAN / Wi-Fi | EE home network |
| --- | --- | --- |
| Recording Studio | http://192.168.0.163:8080 | http://192.168.1.63:8080 |
| Recordings share | `\\192.168.0.163\XR18-Drive` | `\\192.168.1.63\XR18-Drive` |
| X AIR Edit on this Windows PC | Direct mixer address 192.168.0.101 | Manual IP 192.168.0.101 using the saved route below |

## X AIR Edit on the EE-only Windows PC

The user confirmed that this PC stays on EE. Its WiFi adapter (interface index 10) now has this route in both Windows ActiveStore and PersistentStore:

```text
Destination: 192.168.0.101/32
Next hop:    192.168.1.63
Interface:   WiFi (10)
Route metric: 5
```

The default internet gateway remains 192.168.1.254. No firewall, mixer-network or router DHCP settings were changed for this fix. The route applies only to this PC and only to the XR18 address. Windows persistence was verified by reading PersistentStore; a Windows reboot was not performed.

In X AIR Edit, use **Setup → Connection → Manual IP: 192.168.0.101**, select **XR18-32-9B-0F**, and connect with **Mixer → PC** synchronization. Automatic broadcast discovery does not traverse these routed networks. The Archer WAN cable must be connected for EE access.

Before the route was added, a read-only OSC identity request to 192.168.0.101 received no response from this PC. The same request succeeded after adding the route. X AIR Edit connected successfully, confirmed by the user and by its window title identifying XR18-32-9B-0F at 192.168.0.101. The identity request still succeeded after saving the persistent route. Evidence: `artifacts/network/xr18-route-test.json` and `xr18-route-persistent.json`.

The existing UDP 10024 forwarding rule through 192.168.1.63 remains enabled. It answered identity queries, but X AIR Edit discovered the internal mixer IP and its Connect action did not work until direct routing was available. TCP 8080 and TCP 445 forwards for the Pi remain unchanged.

If this PC is later moved onto Archer Wi-Fi, remove the EE-specific route first. An administrator can remove only this entry with:

```powershell
Remove-NetRoute -DestinationPrefix '192.168.0.101/32' -NextHop '192.168.1.63' -InterfaceIndex 10 -Confirm:$false
```

Windows route persistence behavior is documented in [Microsoft's New-NetRoute reference](https://learn.microsoft.com/en-us/powershell/module/nettcpip/new-netroute).

For offline recording timestamps, see [offline-clock.md](offline-clock.md).
