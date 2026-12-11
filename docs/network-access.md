# Home and road access — 26 October 2026

## First-time visitors on Archer Wi-Fi

See [Joining Studio at practice](practice-https.md) for the Studio QR card, LAN DNS settings and certificate renewal.

## Preferred Pi address

Use `xr18-soundengineer.local` for Pi development, deployment and hardware verification (confirmed by the project owner on 14 November 2026). SSH: `xradmin@xr18-soundengineer.local`. Studio: `https://xr18-soundengineer.local:8443`. Prefer this hostname over the historical IP addresses below; resolve it on the current network before diagnosing connectivity.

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

## Studio HTTPS — 9 November 2026

The Pi now serves HTTPS at `https://192.168.0.163:8443` on the recording LAN. Its certificate covers `xr18-soundengineer.local`, `192.168.0.163` and the Archer address `192.168.1.63`. Trust the dedicated studio CA once on each client; see [OpenAI settings and HTTPS](openai-and-https.md).

For EE-side access, the required Archer rule is **TCP external 8443 → 192.168.0.163 internal 8443**. Keep the existing 8080, 445, SSH and mixer rules. No forwarding on the internet-facing EE router is required. A test Pi-only direct route could not reach 8443 and was removed; the existing mixer route was unchanged.

The Pi's Avahi advertisement now uses `eth0`, its active recording-LAN interface. EE clients do not receive this multicast advertisement across the Archer. This Windows PC can keep the chosen `.local` URL using a hosts entry mapping it to the reserved Archer address, `192.168.1.63`. Remove that specific hosts entry if moving the PC onto the Archer network, where native mDNS can resolve the Pi directly. Do not change the default gateway or the existing mixer route.

The user installed the TCP 8443 forwarding rule, and the Windows hosts entry and CA trust are now installed. **https://xr18-soundengineer.local:8443** passed HTTPS and WSS checks from this PC with normal certificate validation; the browser opened it without a certificate warning. Other devices still need their own CA trust and a working hostname resolution path, or can use the certificate-covered IP address appropriate to their network.

Plain network HTTP on TCP 8080 is now blocked on the Pi. The HTTP URLs in the historical table above no longer provide network access. Only internal loopback health checks and SSH-tunnel setup retain HTTP. Use HTTPS on TCP 8443 from either network. The existing Archer 8080 forward is redundant and may be removed; it cannot bypass the Pi's firewall rule.
