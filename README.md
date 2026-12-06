# meshtastic-sim

A planned Meshtastic network simulator and Linux radio emulator for exploring coverage, mesh connectivity, and relay placement without deploying hardware first.

**Status:** Early implementation. A minimal Python simulation slice (free-space and terrain-aware link budgets, reachability, relay planning) and a local map UI exist; the full simulator and Linux radio emulator remain concepts. Python is the preferred implementation language, subject to validation of performance and protocol compatibility.

## Goals

1. **Simulate a Meshtastic network:** estimate which nodes can communicate, how reliably messages travel through the mesh, and where additional relay nodes would improve coverage.
2. **Emulate a Meshtastic transceiver on Linux:** let an unmodified Meshtastic app connect to a virtual radio and interact with the simulated network.

The simulator predicts radio behavior; the emulator exposes that behavior through the device interface expected by the app. Neither requires transmitting over LoRa.

## Network simulation and planning

### Example: Wangen im Allgäu to Ulm

Use the corridor between Wangen im Allgäu and Ulm, Germany, as a reference scenario:

- Can the existing nodes deliver a message between the two locations?
- How many additional nodes are needed, at what spacing, and at which sites?
- Where should LoRa relay nodes be installed to bridge gaps?
- What hop limit is needed, and does it fit the limits of the selected Meshtastic firmware?
- How far can messages travel from a chosen node under the configured conditions?
- What happens when node density or message traffic becomes too high?

There is no single useful answer based on distance alone. Terrain, antenna height, radio settings, traffic, and relay behavior must be part of the scenario.

### Radio and mesh model

The planned model should account for:

- Node coordinates, ground elevation, antenna height and gain, transmit power, and receiver sensitivity.
- Terrain obstruction, line of sight, and propagation losses, with explicit uncertainty where environmental data is missing.
- LoRa region, frequency, modem preset, bandwidth, spreading factor, and airtime; applicable regional power and duty-cycle constraints.
- Meshtastic node roles, channel compatibility, hop limits, duplicate suppression, and the forwarding behavior of a specified firmware version.
- Message rates, background position and telemetry traffic, contention, collisions, retransmissions, and half-duplex radios.
- Packet loss, asymmetric links, offline nodes, and changing network conditions.

Meshtastic broadcasts use **managed flooding**, not a fixed shortest-path routing scheme. Direct messages can use learned next-hop routing in recent firmware. A graph of possible radio links is therefore a planning aid, not proof that a packet will follow a particular route.

The hop limit is a **relay budget**: each rebroadcast consumes one hop. A direct radio transmission needs no relay; a path through two relay nodes needs two rebroadcasts. Raising the limit can increase reach but also consumes airtime and can worsen congestion. More nodes can improve connectivity while reducing delivery reliability under load.

### Compare with existing nodes

Import available node observations from a connected Meshtastic device or app-accessible exports, using documented interfaces where available. Optional public map or MQTT data can supplement these observations; there is no assumed complete, authoritative global node inventory.

Preserve the source and observation time of each record. Compare simulated links and candidate routes with available neighbor reports, RSSI/SNR measurements, traceroutes, and confirmed message deliveries.

**An app node list or map position does not prove an active, direct LoRa link.** Records may be stale, heard through relays, or obtained through MQTT. Nodes with unknown positions cannot be placed reliably on the coverage map. Keep RF-only reachability separate from internet-assisted observations or delivery.

### Connection heatmap

Display nodes, candidate relay sites, possible links, and communication clusters over a map such as **OpenStreetMap**.

For a selected reference node or cluster, estimate the probability that a hypothetical node at each map location can exchange messages with it under the selected scenario:

| Display | Meaning |
| --- | --- |
| Green | High estimated probability of successful communication with the selected node or cluster. |
| Orange | Lower estimated probability or marginal connectivity. |
| Transparent | No modeled connection to the selected network under the current assumptions. |

Make probability thresholds configurable and show the assumed antenna height, radio profile, traffic load, and hop limit. Mark missing data separately: unknown coverage must not look like confirmed disconnection.

Identify mutually reachable communication clusters rather than treating every visible node as part of one network. Bidirectional communication requires both forward and return delivery; one-way reception is not enough. Allow users to inspect candidate paths and distinguish predicted links from measured evidence.

### Relay placement and results

Evaluate existing nodes together with candidate relay sites, prioritizing reliable connectivity with as few additional installations as practical. Include terrain, accessible sites, antenna height, power availability, and permitted deployment locations rather than recommending evenly spaced nodes by default. A physical relay installation does not automatically imply a particular Meshtastic device role.

Report:

- Estimated end-to-end delivery probability and latency under the chosen traffic load.
- Candidate relay locations, additional node count, and inter-node distances.
- Required relay count and hop-limit feasibility for each candidate path.
- Reachable area, communication clusters, and gaps in the target corridor.
- Airtime utilization, congestion, and the impact of adding nodes or increasing the hop limit.
- Sensitivity to node outages, uncertain propagation, and radio configuration changes.

Results are scenario-dependent estimates, not guarantees of real-world coverage. Field measurements should be used to calibrate and validate them.

## Linux transceiver emulator

The emulator should represent a selected simulated node as a device that the Meshtastic app recognizes, with no physical transceiver required.

### Connection and compatibility

Start with the Meshtastic **TCP device API**, normally exposed on port **4403**. Target an app version that supports network connections, initially the Android app. Connect the phone to the Linux host over a reachable local network; Bluetooth emulation is not required for this initial transport. Compatibility with other app platforms must be verified individually.

Use the official `ToRadio` and `FromRadio` Protocol Buffers and serial/TCP framing: the bytes `0x94 0xC3`, followed by the two-byte big-endian payload length and the protobuf payload. Pin the protobuf and emulated firmware versions instead of assuming compatibility with every release.

The emulator must implement the device behavior needed for the app to:

- Complete connection and configuration synchronization, including the protocol's configuration-complete response.
- Read the local node identity, channel and radio configuration, and known-node database.
- Send messages into the simulation and receive messages delivered to the attached node.
- Receive relevant position, telemetry, acknowledgment, and routing events.
- Change supported settings and observe their effect on the simulated network.
- Disconnect and reconnect without losing or contradicting simulated node state.

Delivery status must reflect simulated packet handling, including losses and acknowledgment paths, rather than treating every submitted message as successful. Unsupported operations must follow the pinned protocol's error semantics rather than pretending to succeed.

Bind locally by default; exposing the endpoint to a phone should be an explicit configuration choice on a trusted network. Keep simulated traffic isolated from real radios and public MQTT services unless a user deliberately enables an integration.

## Running the current implementation

The simulation core uses only the Python standard library (3.11+). No installation is required; put `src` on `PYTHONPATH`.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m meshtastic_sim examples/wangen-ulm.json --source wangen
PYTHONPATH=src python3 -m meshtastic_sim examples/wangen-ulm.json --json
PYTHONPATH=src python3 -m meshtastic_sim examples/wangen-ulm.json --html report.html
PYTHONPATH=src python3 -m meshtastic_sim examples/wangen-ulm.json --terrain --source wangen
```

`--terrain` samples 1-arcsecond SRTM tiles (Skadi, AWS Open Data), downloaded lazily and cached under `~/.cache/meshtastic-sim/srtm`; set `MESHTASTIC_SIM_DEM_CACHE` to move it. Each profile gets free-space loss plus Bullington multiple-edge diffraction over the terrain, including Earth curvature; the map's elevation profile shows the first Fresnel zone. `--terrain-source api` uses the public OpenTopoData API instead (cached under `~/.cache/meshtastic-sim/elevation.json`). Terrain, fading, clutter, airtime, and traffic remain approximations or omissions; the output labels the result as an optimistic upper bound.

The interactive map searches places through Nominatim, places nodes by clicking, removes them individually via the marker popup or the × in the node list, computes terrain-aware links and reachability, and plans relay chains with an elevation profile. Hovering the map shows the SRTM ground elevation under the cursor; clicking the elevation profile places an orange point at that distance on the map.

```bash
PYTHONPATH=src python3 -m meshtastic_sim.webapp --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`. The map defaults to local SRTM tiles (`--elevation-source api` switches to OpenTopoData). Map tiles come from OpenStreetMap and the page loads Leaflet from unpkg, so the browser needs network access; relay planning requires the elevation source. Bind to localhost unless you deliberately expose the map.

The **Live LoRa nodes** checkbox adds public Meshtastic nodes from the MeshMap API (`https://meshtastic.liamcottle.net`, configurable with `--live-url`) as purple diamonds, separate from simulated circular nodes. Only nodes heard within `--live-max-age-hours` (default 168) and inside the current map view are fetched; the snapshot is cached for `--live-refresh-seconds` (default 300). These are third-party public positions, not your own hardware; no device or MQTT credentials are required.

Planned nodes can be renamed inline, exported with **Save JSON**, and loaded again by dropping a scenario file onto the drop zone or choosing it. Live nodes, search results, and the orange profile point each have **Add to plan**; the live layer also offers **Add visible live nodes to plan**. Saved files use the same schema as the CLI scenarios (`radio`, `hop_limit`, `nodes`).

## Proposed implementation

Use a shared Python simulation core with three separate consumers:

- **Scenario runner:** loads node inventories, terrain, radio settings, and traffic; runs reproducible, seeded discrete-event simulations and exports results.
- **Map interface:** visualizes connectivity and coverage, edits candidate sites, and compares scenarios.
- **Device API server:** connects the app to one simulated node and advances the simulation in real time.

Keep radio propagation, Meshtastic forwarding behavior, and the client-facing device protocol separate so each can be validated independently. Batch planning runs may advance faster than real time; interactive app sessions must preserve meaningful timing and timeout behavior.

OpenStreetMap provides geographic context, not elevation or RF coverage. Terrain/elevation data needs a separate source. Imported node data, map tiles, and elevation datasets must respect their licenses, attribution requirements, service usage policies, and location privacy.

## Planned validation

- Check simple topologies: direct links, multi-relay paths, disconnected clusters, asymmetric links, and hop-limit exhaustion.
- Compare sparse and dense networks under controlled traffic, including collisions, node outages, and regional airtime constraints.
- Calibrate predictions against measured links and observed delivery results; report uncertainty rather than only idealized range circles.
- Verify the unmodified app can connect, synchronize, exchange messages, change supported settings, and reconnect to the Linux emulator.
- Use the Wangen–Ulm scenario to compare the existing-node baseline with proposed relay placements, including the data sources and assumptions behind each recommendation.

## References

- [Meshtastic mesh algorithms](https://meshtastic.org/docs/overview/mesh-algo/)
- [Meshtastic client API](https://meshtastic.org/docs/development/device/client-api/)
- [Official Meshtastic protobuf definitions](https://github.com/meshtastic/protobufs)
- [Meshtastic Python documentation](https://meshtastic.org/docs/development/python/)
- [Meshtastic Android transport documentation](https://meshtastic.org/docs/software/android/developer/transport/)
- [OpenStreetMap copyright and attribution](https://www.openstreetmap.org/copyright)
