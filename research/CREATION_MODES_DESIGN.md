# ADDON creation modes — architecture proposal

**Status:** two-mode UI/backend is still a design plan; schema-driven physics writer is implemented  
**Applies to:** NFS13 Addon Maker  
**Current code baseline:** v0.2.0a8 (Genesys storage descriptor + supported TorqueCurve array traversal; REPLACE → ADDON plus existing ADDON performance update; FROM SCRATCH still pending)  
**Date:** 2026-12-28

## Objective

Build a genuinely general ADDON production pipeline with two different source strategies and one shared BND2/Genesys construction engine:

1. **REPLACE → ADDON** — ingest a third-party vehicle's own HI/LO BNDLs, discover its complete vehicle-owned resource/dependency graph, and transform that graph into an independent ADDON identity. The source vehicle is the content being ported, not a donor used to patch another vehicle.
2. **FROM SCRATCH — sans véhicule de référence** — construct a new vehicle-owned BND2/Genesys resource graph from documented schemas, technical specifications and supplied vehicle assets. No existing game car or third-party car is required as a donor, identity source, physics source or asset source.

"FROM SCRATCH" must mean what it says: no vehicle donor and no mandatory fallback vehicle used to supply missing resources. Reuse of documented shared/global game resources is allowed where the engine contract requires it, but it must not make any particular vehicle a hidden prerequisite. Vehicle geometry, materials, textures, collision, physics and identity must be created or imported into the new graph through explicit resource builders and validated references.

## Non-negotiable invariants

- REPLACE must transform the selected vehicle's own complete resource graph. It must not depend on the GT-R V4 identity profile, fixed child IDs, fixed GameChangerID deltas, filename-derived identity, a donor car, or an offsets-per-car registry.
- FROM SCRATCH must build the vehicle-owned resource graph without cloning any vehicle BNDL. Schema definitions, tested generic structure builders and shared/global game resources are allowed; another vehicle's identity, physics, geometry, textures or collision are not.
- Decode Genesys field storage as a structured descriptor (value / pointer / array / offset and their ordered indirection levels). A pointer-to-array-of-pointers must not be treated as a contiguous array of inline structs. Unknown layouts remain read-only until their true representation is understood.
- Discover identity and dependency closure through actual object schemas, import tables, resource ownership and typed references. Do not rewrite all nearby numeric IDs or assume universal sourceID+N ranges without evidence.
- All source BNDLs are immutable. REPLACE inputs are read-only; FROM SCRATCH has no vehicle source pair to mutate.
- Shared/global resources must be distinguished from vehicle-owned resources. Preserve valid external shared references, and only embed/retarget dependencies when the schema and runtime ownership rules prove that is required.
- The same semantic physics model and verification layer should serve both modes, but its storage adapters must handle each documented Genesys representation instead of assuming one pointer/array layout.
- A successful binary read-back is not equivalent to runtime loading or an in-game test. Reports must keep schema, serialization, resource-graph, runtime and gameplay proof levels separate.
- The current NFS13Fix manifest contract remains unchanged until optional donor/fallback semantics are explicitly audited and tested. A runtime safety fallback, if retained, is not a source of vehicle assets or physics and must not be required for standalone BNDL construction.

## User experience

Place a prominent mode selector at the top of the main window (two tabs or a two-option selector):

- REPLACE → ADDON
- FROM SCRATCH — Sans véhicule de référence

The common lower sections remain shared: ADDON identity, technical specification, drivetrain/gear preview, asset inputs, output destination, overwrite option, dry-run, graph inspection and conversion. The source panel changes by mode: a BNDL pair for REPLACE; technical data and source assets/build options for FROM SCRATCH. This avoids maintaining two independent GUIs.

### Mode A — REPLACE → ADDON

Source panel:
- HI BNDL path
- LO BNDL path
- optional explicit source vehicle ID
- optional NFS13Fix fallback donor ID (current behavior)

Workflow:
1. Read the selected pair and detect/validate the source ID.
2. Run the dynamic physical inspection on the original HI/LO pair, resolving nested tangent XY, power scalars, mass offsets, aero speed fields and gearbox final drives through Genesys schemas.
3. Run the existing identity retarget plan for HI and LO.
4. If the identity profile is accepted, standard identity conversion remains available.
5. Enable the generic physical writer only when the inspector returns `write_ready: true` for both variants. No GT-R/U9X or per-car fingerprint is required; unknown/ambiguous layouts keep custom writes disabled.
6. Write to a temporary sibling output, reopen and re-inspect both bundles, verify every physical value written, then publish atomically (including the existing opt-in overwrite/rollback behavior).

This mode must not lose the ability to convert a valid mod that has no custom performance sheet.

### Mode B — FROM SCRATCH (sans véhicule de référence)

Source panel:
- no vehicle HI/LO source pair and no donor vehicle picker
- technical sheet: engine/powertrain, dimensions, curb mass, drivetrain, gearbox, suspension, tyre and aerodynamic inputs, each with source/confidence metadata
- asset inputs: supported model/scene format, textures, material definitions, collision geometry and any required authored metadata
- output options: new ADDON identity, manufacturer/model/year/category, package destination and optional runtime fallback policy (separate from asset generation)

Workflow:
1. Validate the supplied technical data and assets. Report missing information explicitly; do not fill unknown vehicle-owned fields by silently copying a native car.
2. Build the minimum complete HI/LO BND2 containers and vehicle-owned Genesys resource graph from documented schema constructors and reusable non-vehicle templates.
3. Allocate new resource IDs and construct all required object/type relationships, import entries, pointer arrays, stream references and resource ownership metadata. No source vehicle ID or donor resource IDs exist in this mode.
4. Generate the VehicleComponent, physical definition, HandlingBehaviour, power curve, gearbox, aero, suspension, collision, graphics/model/material/texture and other required resources from the user's inputs/assets and verified engine contracts.
5. Resolve only documented shared/global game dependencies as external references. A shared resource is not a vehicle donor; its ownership and lifetime must be explicit in the report.
6. Serialize HI and LO, reopen them with an independent reader, validate the complete graph, pointer/array indirections, resource/import closure, IDs, stream placement and semantic read-back. Refuse publication on any unresolved mandatory node or dangling reference.
7. Generate the same addon.json and conversion-report.json contract as REPLACE where possible. Any fallback used by NFS13Fix must be an optional runtime safety policy, not a data source required to create or load the vehicle.
8. Build/import the geometry and associated assets into the new graph. A placeholder workspace may be offered during development, but it must never be presented as a completed FROM SCRATCH vehicle.

This mode needs a real BND2/Genesys graph builder and asset importer. It cannot be implemented by scanning native donor cars and choosing the closest match.

### Generic physical writer — current implementation

The historical standalone V4.0.3 tool remains a GT-R Egoist / U9X calibration utility, but Addon Maker no longer imports its donor fingerprint or static offsets. The new Addon Maker writer uses dynamic field offsets returned by `inspect_performance_layout(hi, lo)`:

- `Power_curve` scalar fields are resolved through Genesys member hashes and checked as inline float32 fields.
- `TorqueCurve` is resolved from the complete ordered Genesys value-type descriptor, including all pointer/array/offset indirection levels and the linked count property. The reader must distinguish pointer → inline-struct array, pointer → pointer array, pointer-to-pointer and other documented layouts. Each point is followed through its actual storage representation and import references; schema stride is used only when the element is proven inline. The nested TangentIn and TangentOut type IDs must resolve to a Point2D schema containing an inline float2 XY member.
- Every gearbox schema child is discovered through the Engine schema; its `Differential` member must be an inline float32 field.
- Aero DesignTopSpeed and BoostTopSpeed are resolved through the AerodynamicBehaviour schema.
- The PhysicalDefinition → RigidBodies array is decoded through schema fields, and each RigidBody.Mass absolute offset is returned.
- HI and LO offsets are computed independently. Missing schemas, pointers where inline values are expected, fields outside the data chunk, import overlap, writable-field overlap, invalid values or mismatched torque-point counts block writing.

In REPLACE mode, the current prototype keeps the source curve's point count and samples the generated three-knot Hermite curve; it also proportionally scales the source rigid-body mass distribution and scales detected aero and final-drive values. These are source-preserving approximations, not a FROM SCRATCH construction strategy. In FROM SCRATCH, point count, mass distribution, gearbox, aero and chassis values must be generated from the technical/asset model, not copied from another car. Gear count, individual gear ratios, shift thresholds, transmission topology, tire grip, downforce, 0–100 and Rollout remain separate modelling tasks until their schemas and calculations are implemented.

This removes per-car physics fingerprints from the fields it currently supports; it does not make the implementation universal. The inspector now decodes the four ordered 2-bit Genesys value-type slots and supports pointer → inline-struct array plus pointer → array → chunk-local point pointers. It validates each point's bounds/alignment/uniqueness and checks the Genesys count-property link against the declared count field. External resource-import-backed point entries and other operator chains still fail closed until a resource-aware adapter is implemented. Synthetic coverage passes, but the real Supra 122682 HI/LO pair has not yet been rerun; do not treat the public schema printout or synthetic tests as proof of the actual BNDL's element ownership.

Likewise, the current identity converter still uses a narrow V4 graph profile. Replace it with schema-driven dependency-closure discovery and a generic identity/resource-ownership transform. The five +4..+8 children and +23 handling key remain observations of one profile, not universal Chameleon rules.

The same semantic physics model and validation API should serve REPLACE, FROM SCRATCH and existing-ADDON updates, but each mode needs a suitable storage adapter. REPLACE reads/writes the source vehicle's actual graph; FROM SCRATCH invokes resource constructors and serializers with no vehicle donor; existing-ADDON updates read/write the already-generated graph. The current GUI implements REPLACE and existing-ADDON update only. No no-donor FROM SCRATCH builder exists yet.

## Shared backend architecture

Refactor the current command flow around one source request/plan rather than branching into separate converters:

- CreationMode: replace_to_addon or from_scratch.
- ReplaceSource: HI/LO paths, detected source identity, format/version metadata and immutable source hashes.
- FromScratchInput: new ADDON identity, technical specification, model/scene assets, textures, materials, collision input and explicit shared-resource policy; it contains no donor vehicle ID or vehicle BNDL path.
- ConversionRequest: mode, source/input payload, target ADDON ID, manufacturer/model metadata, physics/chassis inputs, output and overwrite policy. Any runtime fallback option is optional and isolated from construction inputs.
- ResourceGraph: typed resources, ownership (vehicle-owned vs shared/global), dependency edges, stable new IDs, import table and stream placement.
- GenesysFieldDescriptor: raw value flags plus decoded ordered 2-bit slots and resolved storage path. It must represent nested pointers, offsets, arrays and count links without collapsing them to a boolean is_pointer.
- ResourceGraphBuilder: schema-driven constructors/serializers for mandatory vehicle objects and their dependencies.
- ConversionPlan: graph closure, identity transform (REPLACE), generated-resource plan (FROM SCRATCH), semantic physics plan, assets, manifest preview and report evidence.
- One executor performs staged writes, independent read-back, graph validation and final publication for either mode.

Potential module boundaries:
- genesys_layout.py: value-type descriptor decoding and typed pointer/array/offset traversal.
- resource_graph.py: graph discovery, vehicle-owned/shared ownership classification and generic identity/resource-ID transform.
- bndl_builder.py: new BND2 container/resource/import-table construction for FROM SCRATCH.
- physical_layout.py / performance.py: semantic physics model plus per-layout serialization adapters.
- assets.py: model/mesh, material, texture and collision import/compilation into the generated resource graph.

The GUI should only collect a ConversionRequest and display plan/report output. It should not implement independent retargeting or physics logic.

## Asset workspace scaffold

Initial FROM SCRATCH output may contain:

```text
ADDON_<name>/
  VEH_<new-id>_HI.BNDL
  VEH_<new-id>_LO.BNDL
  addon.json
  conversion-report.json
  assets/
    source/
      models/
        README.md
      textures/
        README.md
      materials/
        README.md
    work/
      README.md
    converted/
      HI/
        README.md
      LO/
        README.md
    README.md
```

These folders are workspace placeholders, not runtime-loaded custom assets. In the no-donor FROM SCRATCH mode, the generated BNDLs must not contain a cloned donor vehicle graph. A future importer/compiler must build valid Chameleon resources from supplied meshes, materials, textures and collision data, then connect them to the schema-generated vehicle graph. The report and marker files must say this plainly. Do not claim that dropping FBX/OBJ/PNG files into the scaffold changes the in-game vehicle.

For REPLACE, the asset pipeline preserves/transforms the source vehicle's own dependency closure while keeping shared/global resources external where required. For FROM SCRATCH, it creates the vehicle-owned assets/resources instead of copying them from a car. Both modes must distinguish owned from shared/global resources, preserve valid external references and validate HI/LO. Blindly changing every nearby resource ID is prohibited.

## Output and safety

- Reuse the a5 safe overwrite mechanism in both modes.
- REPLACE source BNDLs are immutable; record their hashes and assert they remain unchanged.
- FROM SCRATCH must not read or clone any vehicle BNDL as a donor. Any shared/global dependency must be explicitly classified and documented.
- Record creation_mode, source/input hashes, resource ownership, dependency closure, generated IDs, schema variants, physics plan, independent read-back and asset compilation status in conversion-report.json.
- Do not force a vehicle donor ID into the manifest for FROM SCRATCH. Audit the existing NFS13Fix donorVehicleId/fallback behavior separately; if retained for runtime safety, make it optional or independent of resource construction. No fallback vehicle may supply missing vehicle-owned resources.

## Test strategy

1. Genesys value-type fixtures cover all ordered 2-bit combinations used by value, pointer, array, offset and count semantics.
2. Synthetic pointer → inline array, pointer → pointer array, pointer-to-pointer and offset-based arrays are traversed exactly; malformed/dangling/import-overlapping graphs fail closed.
3. Real REPLACE pairs with different object/resource layouts (including the Supra 122682) are inspected HI and LO, with offsets derived from actual schemas/imports rather than a vehicle profile.
4. Resource dependency closure separates vehicle-owned resources from shared/global dependencies and can be retargeted without numeric-range assumptions.
5. REPLACE output reopens with exact resource/import closure, ID, stream and semantic read-back; source hashes remain unchanged.
6. FROM SCRATCH builds a minimal vehicle graph with no vehicle BNDL input, no donor identity and no donor assets; all mandatory resources and import edges are validated.
7. FROM SCRATCH model/material/texture/collision assets are compiled/imported into the generated HI/LO graph and load in Solo Free Roam.
8. Synthetic schema variants with different nested offsets use the same semantic writer without any vehicle-ID or donor-hash fingerprint.
9. Unknown/overlapping fields are rejected without mutating source resources; supported pointer-array layouts are handled rather than blanket-rejected.
10. Overwrite, staged publication and rollback work in both modes; original source BNDLs are never modified.
11. End-to-end Solo Free Roam validation is performed for representative REPLACE and FROM SCRATCH packages before declaring either mode supported.

## Recommended implementation order

1. Fix and generalize Genesys field descriptor decoding, starting with the real TorqueCurve pointer → array → pointer representation. Add precise diagnostics and synthetic tests; do not relax validation without following the real storage graph.
2. Complete a generic typed Genesys object/resource graph walker, including import-table traversal, pointer arrays, ownership and shared/global dependency classification.
3. Replace the V4 vehicle identity profile with a graph-driven REPLACE transformer. Prove it against the Supra 122682 and several structurally different retail PC pairs.
4. Generalize the semantic physics reader/writer so it consumes typed layout adapters and supports the actual storage layouts of each vehicle; report unsupported fields without inventing offsets or copying a donor layout.
5. Build the FROM SCRATCH BND2/Genesys resource assembler with no vehicle donor, then generate mandatory identity, physical, handling, gearbox, aero, collision and graphics structures from documented schemas and technical data.
6. Implement the model/material/texture/collision asset importer as part of the no-donor builder; a scaffold alone is not a FROM SCRATCH vehicle.
7. Reconcile the NFS13Fix manifest/runtime contract so the generated standalone graph does not require an asset/physics donor. Keep any runtime safety fallback optional and separate.
8. Validate both modes with independent BNDL read-back and representative Solo Free Roam tests. Optimization comes after functional portability.

## Current decision

The previous "FROM SCRATCH = clone a native donor" design is superseded and must not guide implementation.

Adopt two true modes with one shared typed resource-graph engine:
- REPLACE ports the selected vehicle's own complete vehicle-owned graph and its dependencies into a new ADDON identity. No GT-R V4 profile or per-car rules may be a permanent gate.
- FROM SCRATCH constructs a complete standalone vehicle-owned graph and imports user-supplied assets without any vehicle donor/reference.
- Shared/global game resources may be referenced only when their semantics and runtime ownership are documented; they are not donor vehicles.
- A runtime fallback vehicle, if the current NFS13Fix manifest/runtime requires one, is a separate optional safety behavior and must never be used to provide missing physics/model/resources.

Current implementation is still v0.2.0a8: REPLACE conversion is restricted by its V4 identity graph; physical inspection now has descriptor-driven TorqueCurve reading, but the Supra HI/LO pair still needs to be rerun to confirm its concrete storage variant; existing-ADDON reopen/update exists in code but has no real user package update test. The no-donor FROM SCRATCH resource builder and asset importer do not exist yet. Do not claim universal portability or FROM SCRATCH support until these stages have real tests and game validation.


## 2026-12-28 — Contrat ADDON commun et cible runtime confirmée

Les deux modes convergent vers un **même package ADDON autonome** et un même contrat consommé par NFS13Fix Plus :

- **REPLACE → ADDON** copie/transforme le graphe vehicle-owned du véhicule source sélectionné. Toute ressource partagée/globalement référencée doit être classée par preuves ; un donor vehicle ne doit jamais fournir les ressources manquantes.
- **FROM SCRATCH** génère toutes les ressources véhicule-owned à partir des schémas et des actifs, sans BNDL ni identité de voiture de référence.
- **Package** : métadonnées déclaratives, bundles HI/LO, intégrité, dépendances game-shared prouvées et catalogue de ressources si le runtime en a besoin.
- **NFS13Fix Plus** : Package Registry + Resource Resolver + Native Game Adapter. Il découvre les dossiers au démarrage et charge chaque package par le même code générique ; aucune nouvelle voiture ne doit exiger une mise à jour du plugin.

Ne pas figer le schéma v2 tant que l'audit n'a pas établi la relation entre les clés runtime 32 bits, le contexte du véhicule, les ResourceID 64 bits, types, streams et variantes HI/LO. Le catalogue peut être dérivé au chargement uniquement si cette relation est non ambiguë et validable ; sinon il doit être généré par Addon Maker et inclus au package.

Le champ legacy donorVehicleId reste nécessaire au runtime actuel. Ne pas le rendre facultatif en avance : le code courant copie des VehicleList rows depuis un donneur et retry des recherches de ressources avec des clés donneur. La compatibilité v1 doit être une étape de migration distincte de la prise en charge réelle des packages autonomes.

La conception détaillée et l'inventaire runtime sont dans :
- §research/GENERIC_PACKAGE_CONTRACT_DESIGN.md§ (Addon Maker)
- §docs/GENERIC_ADDON_RUNTIME_ARCHITECTURE.md§ (NFS13Fix Plus)
- §contexte/HANDOFF_NFS13_PROJECTS.md§ (handoff maître).

**Statut :** architecture acceptée ; documents mis à jour ; aucune fonctionnalité runtime donorless ni retargeter universel n'est encore déclarée terminée.


## 2026-12-28 — ResourceGraph v3 : portée réelle du premier walker générique

Le diagnostic read-only Addon Maker traverse maintenant tous les imports BNDL dont la cible est présente localement, quel que soit le type de ressource ; GenesysType (0x014) est gardé à part comme métadonnée de schéma. Ce jalon couvre la fermeture des imports resource-table, pas encore les relations internes pointer/array résolues dans chaque payload de GenesysObject, et il ne prend aucune décision d'ownership.

- Profile v3 : pc-retail-typed-resource-graph-inspection-v3.
- Code commit bce10bf38bbabca4c58ca1b994c92cbe641f2a53.
- Tests commit ba629da721450e3303ecaca0635e4e3dc515fbf1.
- CI #52293887252 : success, 120 tests.
- Conception et premiers résultats réels : research/GENERIC_PACKAGE_CONTRACT_DESIGN.md.

La phase générique d'ownership/classification demeure à construire. Les imports absents de la paire HI/LO doivent être résolus au niveau global du jeu avant d'être classés shared, unresolved mandatory ou missing. De même, les 7 différences de placement de streams et les 18 références graphiques variant-specific observées sur le GT-R v2 montrent que REPLACE doit transformer HI et LO séparément, sans supposer que le graphe logique est identique.


## 2026-12-28 — Noms des types BNDL dans le diagnostic ResourceGraph

Le module `src/nfs13_addon_maker/resource_types.py` fournit des noms de référence aux types BNDL connus, et l'inspecteur v3 annote les nodes/edges avec ces labels. La liste provient de BNDLExplorer `bndlx/restypes.py` (revision `9e2ed011d9497adc417c203798304d2c0fa34e5b`), qui précise que les noms proviennent de debug data du prototype PS3. Ils sont donc des étiquettes de recherche, pas une preuve de layout payload PC.

- Module: `resource_types.py` commit `c3c750ccf19bdb439f5b6d737e266162c4ac07df`.
- Inspector: commit `a52e7d9478b1a8609e3f4f581a910ab4acad82cd`.
- Tests: commit `568a635721608445e90ee2371d28dcbc08f3549d`, CI #52295091433 success, 123 tests.

Les labels Model (0x051), PolygonSoupList (0x060), AnimationList (0x0B0), Skeleton (0x0B2) et Animation (0x0B3) améliorent l'analyse du graphe, mais n'autorisent aucune décision d'ownership ou de rewrite. Les types non connus gardent un fallback hex stable.


## 8. Five-phase product roadmap and gating (2026-12-28)

The canonical specification is `dumps-and-other-files/contexte/MASTER_SPEC_NFS13_ADDON_PLATFORM.md`.

- **Phase 1 (current / immediate):** eliminate runtime donor dependency, define v2 package contract, keep HI/LO resource graphs distinct, prove ownership and identities, and integrate with an autonomous Package Registry / Resource Resolver.
- **Phase 2 (blocked by Phase 1):** auto-port Forza Motorsport 2 and 4 via Blender Headless, extracting models, modular parts, HI/LO LODs, ConvexHull and physical data.
- **Phase 3:** Garage restoration and ProStreet-style complete modular tuning, livery/DDS authoring, engine swaps, Grip/Drift tyres, specialization packs, exclusive kits and beta weapons.
- **Phase 4:** career, SpeedPoints reputation/currency, Jackspot progression/extraction, impound, fallback car, HP/service stations, event loop and Most Wanted rivals.
- **Phase 5 (optional):** native DirectX 11 visual enhancement hooks without ReShade.

REPLACE → ADDON consumes the actual source vehicle as conversion input only; FROM SCRATCH consumes technical specs and imported assets. Neither output may rely on a native runtime donor. Do not start Phase 2 work before Phase 1 passes in-game without `donorVehicleId`.
