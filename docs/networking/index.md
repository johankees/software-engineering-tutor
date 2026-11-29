# Networking

What really happens between `client.Do(req)` and the response: packets, connections, names and certificates.

## Why go deeper?

Your service talks to the network all day. When it works, you never look. When it breaks, the errors are vague:

- `connection reset by peer`, but only sometimes, and only behind the load balancer.
- `i/o timeout` after exactly 30 seconds, and nobody set 30 seconds.
- `x509: certificate signed by unknown authority` on one machine, not on another.
- A DNS change was made an hour ago, and half the traffic still goes to the old server.
- The service is fast in tests and slow in production, and the slow part is "before the handler runs".

Each one has a clear cause, one layer below HTTP. This chapter walks down the layers so you can find it.

## The big picture

```mermaid
sequenceDiagram
    participant C as Client
    participant D as DNS resolver
    participant S as Server
    C->>D: Where is api.example.com?
    D-->>C: 203.0.113.10 (TTL 300)
    C->>S: TCP SYN
    S-->>C: SYN-ACK
    C->>S: ACK
    C->>S: TLS ClientHello
    S-->>C: ServerHello + certificate
    C->>S: HTTP request (encrypted)
    S-->>C: HTTP response (encrypted)
```

1. **A name becomes an address** (DNS).
2. **An address becomes a connection** (TCP, or QUIC for HTTP/3).
3. **A connection becomes private** (TLS).
4. **Only then** does HTTP send your request. Each step costs round trips, and each step can fail on its own.

??? term "Round trip (RTT)"

    A **round trip** is a message going to the other side and the answer coming back. The time it
    takes is the **round-trip time** (RTT): under 1 ms in one data centre, a few ms in one city,
    about 80 ms across the Atlantic. `ping` measures it. A step that needs one round trip can never
    be faster than the RTT, whatever the bandwidth.

## Reading order

Each page builds on the one before it.

| #   | Page                                            | You will learn                                                                           |
| --- | ----------------------------------------------- | ---------------------------------------------------------------------------------------- |
| 1   | [Layers and packets](layers-and-packets.md)     | IP addresses, subnets, routing, ports, MTU, and reading a packet in `tcpdump`            |
| 2   | [TCP](tcp.md)                                   | Handshakes, sequence numbers, windows, congestion, `TIME_WAIT`, keep-alives, resets      |
| 3   | [DNS](dns.md)                                   | Resolvers, record types, TTLs and caching, `ndots`, how Go resolves names                |
| 4   | [TLS and certificates](tls.md)                  | Keys, certificate chains, the TLS 1.3 handshake, SNI, mTLS, why clocks matter            |
| 5   | [HTTP/1.1, HTTP/2 and HTTP/3](http.md)          | Framing, connection reuse, multiplexing, head-of-line blocking, QUIC, Go's `http.Client` |
| 6   | [Load balancers and proxies](load-balancers.md) | L4 vs L7, reverse proxies, health checks, timeouts at every hop, `X-Forwarded-For`       |
| 7   | [Debugging the network](debugging.md)           | `dig`, `curl -v`, `ss`, `tcpdump`, Wireshark, and a checklist for "it can't connect"     |

## How each page works

The same shape as the [Fundamentals](../fundamentals/index.md): **Why care?**, **The idea**, **Under the hood**, **Try it**, **Traps** and **Check yourself**. All output comes from real runs on Linux (Ubuntu 24.04, kernel 5.15, Go 1.27.4, curl 8.23, OpenSSL 4.1). Some of it is what you see when Linux runs in a VM such as WSL2; the pages say where, and what native Linux shows. We capture real traffic between `orderctl` and `ordersd` from the [Go chapter](../go/index.md), so every packet on these pages is one you can make yourself.

## You need a Linux kernel (for some of it)

The protocols are the same everywhere, but many tools on these pages are Linux tools: `ip`, `ss`, `sysctl net.*`, network namespaces (`unshare -Urn`) and packet sockets.

- **Linux**: everything works as shown.
- **Windows**: use WSL2. Its networking differs from native Linux in a few places (DNS proxy, mirrored mode, port range); [Debugging the network](debugging.md#wsl2) lists them.
- **macOS**: most Go programs (not the ones that use Linux system calls), `curl`, `openssl`, `dig`, `nc` and `tcpdump` work directly. For `ip`, `ss`, namespaces and the packet-socket labs, use a Linux VM (Lima, Colima, OrbStack or UTM). [Debugging the network](debugging.md#macos) lists the macOS commands for each step.
