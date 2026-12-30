# GT-R 435169 — projection complète des références entrantes du ResourceGraph (30 décembre 2026)

## Correction de lancement depuis un répertoire externe (30 décembre 2026)

La première exécution par PowerShell a révélé que le script importait
`research.finalize_resource_graph_unresolved_imports` sans ajouter au préalable
la racine du dépôt à `sys.path`. Quand le script est lancé par chemin absolu depuis
un dossier de travail extérieur au dépôt, Python place le dossier `research/`
dans `sys.path[0]`, mais pas son parent : l'import du package `research` échoue.

Le script calcule maintenant `REPO_ROOT = Path(__file__).resolve().parents[1]`
et l'insère dans `sys.path` avant l'import partagé. Un test de non-régression
lance le véritable CLI dans un sous-processus dont le répertoire courant est un
dossier temporaire extérieur au dépôt.

Validation CI après les corrections de code : run `52734728404`, commit
`5da28a65e89f3b795e16110681fe2ba4221a5b65`, job `unittest` réussi,
**152 tests réussis**, dont `test_cli_runs_from_working_directory_outside_repository`.
Le compileall Python est également passé. Le lancement par chemin absolu ne
requiert donc pas de se placer dans la racine du dépôt.

## Pourquoi le catalogue brut doit encore être conservé

Le scan PC initial a filtré 167 892 arêtes d'import vers les 335 ResourceID du ResourceGraph GT-R :
- 241 ResourceID sont des nœuds déjà présents dans les graphes HI/LO ;
- 94 ResourceID sont les cibles externes de leurs tables unresolved_imports.

Le compact unresolved-only déjà publié contient 47 890 arêtes vers les 94 cibles externes. Il ne contient pas les 120 002 arêtes restantes vers les 241 IDs de nœuds et leurs provenances sources. Ces références entrantes peuvent déterminer si des ressources du graphe GT-R sont également référencées par d'autres véhicules ou sous-systèmes. Elles sont donc pertinentes pour distinguer package-owned et game-shared, et pour évaluer les collisions ResourceID.

Le catalogue brut d'environ 9 Go est seulement présent dans le dossier utilisateur local. Il n'a pas été trouvé dans dumps-and-other-files ni dans ai-stuff. Aucun scan BNDL supplémentaire ne doit être lancé pour cet audit : le raw JSON existant est la source.

## Outil de projection ajouté

Addon Maker main contient :
research/project_resource_graph_full_import_edges.py

Commit : 657e4c79fa38218b005ba1c063927052e9ded3f7
Blob : ed374a986c67500143388e3587a6da2fa76d275a

Tests :
tests/test_resource_graph_full_import_edge_projection.py
Blob : 419c363f339b31a88353a6b96affbd20fd9f2320

GitHub Actions Python tests : run 52722741616, conclusion success.

### Comportement et contrat de sortie

Le script utilise le lecteur JSON incrémental déjà validé dans finalize_resource_graph_unresolved_imports.py. Il lit un objet d'arête à la fois, sans matérialiser le document brut en mémoire, et n'ouvre aucun BNDL.

Chaque arête est conservée avec :
- BNDL source relatif ;
- ResourceID source complet 64 bits ;
- type BNDL source et stream source ;
- index d'import ;
- raw_offset, offset masqué, high-bit et padding ;
- ResourceID cible complet 64 bits et low32 ;
- target_match_count et target_resolved_in_scan ;
- matched_report_uses.

Les trois tableaux répétés sur chaque arête sont dédupliqués par ResourceID cible et stockés une seule fois :
- target_matches_in_scanned_bundles ;
- matched_resource_graph_nodes ;
- matched_unresolved_resource_graph_imports.

Toutes les métadonnées globales du catalogue original (profil, root, chemins BNDL découverts, rapports source, filtres, compteurs, erreurs, provenance des 94 cibles et matches ResourceTable) sont conservées sous source_catalog_metadata.

Le script vérifie les 335 IDs exacts déclarés, les comptes node/unresolved, le scan complet sans erreur, chaque ResourceID cible, les offsets, le low32, la cohérence des copies de provenance répétées, le nombre exact d'arêtes écrit et les 47 890 / 120 002 arêtes attendues à partir des catégories. Il écrit un temporaire JSONL d'arêtes, puis un JSON compact minifié final. L'entrée brute n'est jamais modifiée.

Sortie :
gtr-435169-graph-incoming-edge-provenance-v1.json

Le résultat comprend les 167 892 arêtes, pas seulement les 120 002 nouvelles arêtes. Les 47 890 arêtes unresolved sont conservées avec leur provenance source détaillée, ce qui en fait une archive normalisée complète du catalogue filtré.

## Commande locale unique

Cette opération est nécessaire car le raw 9 Go n'est pas disponible dans les dépôts accessibles ici. Elle ne relit pas les 2 068 BNDL et ne fait aucun test runtime.

~~~powershell
$root = "D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker"
git -C "$root" pull --ff-only origin main
git -C "$root" rev-parse --short HEAD

$kit = "D:\EA\mw2012-research\addon_cars\GTR-435169-Full-PC-BNDL-Scan-Kit\gtr_435169_full_root_scan_kit"
$out = Join-Path $kit "gtr-435169-installed-scan"

py -3.11 "$root\research\project_resource_graph_full_import_edges.py" --input-catalog (Join-Path $out "gtr-435169-global-unresolved-import-catalog-v1.json") --output (Join-Path $out "gtr-435169-graph-incoming-edge-provenance-v1.json")
~~~

Le script imprime :
- total d'arêtes préservées ;
- arêtes ciblant les 241 nœuds ;
- arêtes ciblant les 94 imports unresolved ;
- ResourceID sources distincts ;
- BNDL sources distincts ;
- taille de sortie ;
- SHA-256 de sortie.

Publier ensuite le JSON résultat dans dumps-and-other-files/main et transmettre son URL.

## Résultat de la première génération locale — 30 décembre 2026

L'exécution locale a réussi après le correctif import-path, depuis le répertoire du kit.
Aucun scan BNDL n'a été relancé et le fichier brut n'a pas été modifié.

Compteurs :
- arêtes préservées : **167 892** ;
- vers les 241 IDs de nœuds : **120 002** ;
- vers les 94 cibles unresolved : **47 890** ;
- ResourceID sources distincts : **11 622** ;
- BNDL sources distincts : **479**.

Fichier généré : `gtr-435169-graph-incoming-edge-provenance-v1.json`
- taille : **63 815 284 octets** ;
- SHA-256 : `42c00db9457ef03e3bfb35fbf4d0ca5adc0ccb68f802099cd33ecda084fffbd6`.

Les compteurs correspondent exactement aux valeurs attendues et l'outil a terminé normalement. Le fichier est encore local : publier le JSON dans `treizederfer-web/dumps-and-other-files` sur `main`, puis fournir son URL pour l'inspection distante.

## Feu vert pour suppression du raw 9 Go

Pas encore autorisé. Attendre que le JSON projeté soit publié puis vérifié :
- source_filtered_edge_count == 167892 ;
- graph_node_incoming_edge_count == 120002 ;
- unresolved_import_target_incoming_edge_count == 47890 ;
- total des deux catégories = 167892 ;
- 335 IDs exacts dans les filtres source ;
- provenance par cible et compteurs BNDL cohérents ;
- zéro erreur et les champs d'import complets.

Après vérification, le raw pourra être supprimé localement : le nouveau JSON contiendra les 167 892 arêtes détaillées, les tables de matches dédupliquées, les owners ResourceGraph, la provenance unresolved, les chemins BNDL et les métadonnées de scan. Le compact unresolved-only existant et les manifestes d'inspection restent à conserver comme artefacts indépendants.

Je donnerai explicitement le feu vert de suppression après cette vérification ; ne supprimer le raw avant.
