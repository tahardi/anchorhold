# WireGuard VPN

Lets the laptop and phone reach the home network from anywhere.

The server runs on the home server with `wg0` on 10.8.0.1/24 and UDP port 51820 forwarded on the router. Each device has its own key pair and a peer entry with one address, 10.8.0.2 for the laptop and 10.8.0.3 for the phone. `AllowedIPs = 10.8.0.0/24, 192.168.1.0/24` on the clients sends only home traffic through the tunnel.

Turn on `net.ipv4.ip_forward` and add a masquerade rule, or clients connect but reach nothing. The phone needs `PersistentKeepalive = 25` to survive mobile network changes.
