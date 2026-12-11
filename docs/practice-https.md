# Joining Studio at practice

Join the Archer Wi-Fi, then scan the [Studio QR card](assets/practice-network/studio-qr.png). The address on the card is `https://xr18-molecules.duckdns.org:8443/`. The band can use the card without mobile data or a certificate profile. A phone that asks whether to stay on Wi-Fi without internet needs to stay connected. Studio and Showtime still apply their normal access and pairing rules.

## Archer setup and acceptance

The Archer gives clients the Pi's DNS address through DHCP. On the Archer, open **Advanced → Network → DHCP Server**, record the current DNS fields for rollback, set **Primary DNS** to the Pi's reserved Archer LAN address and leave **Secondary DNS** empty. Some firmware displays an empty address as `0.0.0.0`. Keep the existing IP reservations and DHCP server. The Pi forwards other DNS names to the Archer's existing LAN resolver when internet is available. The router's WAN DNS must remain independent of the Pi to avoid a forwarding loop.

Disconnect and reconnect the test phone to refresh its lease. Unplug the Archer WAN cable, keep the Pi connected to Archer Ethernet and turn off the phone's mobile data. Use a phone that has never trusted the Studio CA. Scan the card and verify that the browser opens Studio. If a phone uses a manually selected external DNS or VPN, check which resolver it is using on the practice network.

## Pi installation

The deployment scripts expect the existing XR18 Recovery gateway on port 8443, a reserved Pi IPv4 address and Debian packages `lego` and `dnsmasq-base`. Set `host`, `pi_ip` and `router_ip` to the full Duck DNS hostname, the Pi's LAN address and the router's LAN address. The commands below run from `deploy/practice-network` in an administrative shell on the Pi. Perform the initial gateway reload with Studio idle.

Provision the Duck DNS account token in `/etc/xr18-studio/duckdns.token` through a private prompt with mode 0600, owned by root. Restrict the ACME state directory to root. The following steps use the account email chosen by the owner and require the owner's acceptance of the Let's Encrypt subscriber agreement. The public DNS check needs internet at home. Practice clients resolve the Studio hostname on the Pi.

```sh
umask 077
install -d -m 700 /var/lib/xr18-practice-https
read -r -p 'ACME registration email: ' account_email
printf '%s\n' "$account_email" > /var/lib/xr18-practice-https/account-email
export DUCKDNS_TOKEN_FILE=/etc/xr18-studio/duckdns.token
export DUCKDNS_PROPAGATION_TIMEOUT=240
lego --path /var/lib/xr18-practice-https/acme --email "$account_email" \
  --dns duckdns --domains "$host" --dns.resolvers 1.1.1.1:53 --accept-tos run
python3 install-dns.py "$host" "$pi_ip" "$router_ip"
install -m 755 practice-https.py /usr/local/libexec/xr18-practice-https.py
python3 /usr/local/libexec/xr18-practice-https.py install "$host"
install -m 644 xr18-practice-renew@.service xr18-practice-renew@.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "xr18-practice-renew@$host.timer"
systemctl start "xr18-practice-renew@$host.service"
```

The gateway selects a certificate by hostname. Both names use the same existing Studio and Recovery routes. The installer saves the original configuration, checks the new certificate and key, tests nginx configuration and verifies a live TLS handshake after reloading. If activation fails it restores the previous configuration and certificate selection. Future gateway changes should preserve the public server block and its shared routes.

The timer checks after boot and every six hours while running, with a short randomized delay. When 30 days or less remain on the current certificate, the Pi attempts online renewal. The key and chain switch together. A new certificate waits for Studio to be idle before the gateway reloads. Power up the rig with internet regularly and check the timer, especially before a long offline run.

```sh
systemctl list-timers 'xr18-practice-renew*'
systemctl show "xr18-practice-renew@$host.service" -p Result
openssl s_client -connect 127.0.0.1:8443 -servername "$host" </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates
```

## Rollback

First restore the Archer's previous **DHCP DNS** values and reconnect clients so they receive the old settings. When Studio is idle, disable the practice services and restore the gateway configuration. Review later edits to the gateway or its shared routes before restoring the original snapshot.

```sh
systemctl disable --now "xr18-practice-renew@$host.timer"
systemctl stop "xr18-practice-renew@$host.service"
systemctl disable --now xr18-practice-dns.service
nginx -t -c /etc/xr18-studio/recovery-nginx.before-practice
install -m 644 /etc/xr18-studio/recovery-nginx.before-practice /etc/xr18-studio/recovery-nginx.conf
nginx -t -c /etc/xr18-studio/recovery-nginx.conf && systemctl reload xr18-gateway
```

Check the original trusted Studio URL and Recovery page. The original certificate and key remain at their existing paths. Retain the ACME state for a future reinstall.

## Pi delivery on 27 November 2026

Let's Encrypt issued the initial certificate using a Duck DNS TXT record. Its expiry is 25 February 2027 at 17:04 UTC. The installed DNS service answered for Studio on the LAN and forwarded an unrelated lookup online. A cold copy of the same resolver returned the Studio LAN address in a network namespace with no WAN route. A test client using the Pi resolver and restricted to its LAN IP passed trusted HTTPS for Studio and Recovery and received a live Studio WebSocket message. To repeat the client checks on Archer Wi-Fi in an environment with aiohttp installed, run `python3 check-client.py "$host" "$pi_ip"`.

Fresh Windows Chrome profiles rendered Studio on both hostnames through the existing EE-side forward with test hostname resolution. Windows curl verified the new public name. Its private-CA revocation check on the older name was unavailable. The Pi verified the old name with the Studio CA. The gateway rollback configuration passed nginx's syntax test. The timer is enabled and its initial check succeeded with a fresh certificate. An actual future renewal and a physical first-phone visit on unplugged Archer Wi-Fi are separate checks.

[XRSM-84](https://kelvinkroll.atlassian.net/browse/XRSM-84) · [Duck DNS TXT API](https://www.duckdns.org/spec.jsp) · [Let's Encrypt DNS validation](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge)
