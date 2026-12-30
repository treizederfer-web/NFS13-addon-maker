# GT-R 435169 — audit des références entrantes et de l'ownership (30 décembre 2026)

## But et état

Le compact gtr-435169-graph-incoming-edge-provenance-v1.json est la source exhaustive des 167 892 imports filtrés. Il contient 120 002 arêtes qui ciblent les 241 IDs déjà présents dans les graphes ResourceGraph HI/LO et 47 890 arêtes vers les 94 cibles externes unresolved.

Le connecteur GitHub ne peut pas renvoyer le fichier monolithique de 63 815 284 octets dans une seule réponse (limite de transport), et le JSON est minifié sur une seule ligne. Cette limitation concerne uniquement la lecture distante du gros fichier : le compact est bien publié et son SHA-256 / Git blob ont déjà été vérifiés.

Un nouvel outil Addon Maker agrège les 120 002 arêtes des 241 nœuds sans relire le jeu :

- research/audit_resource_graph_incoming_ownership.py
- tests/test_resource_graph_incoming_ownership_audit.py

## Ce que l'audit calcule

Pour chacun des 241 ResourceID nœuds :
- provenances des nœuds HI/LO et emplacements ResourceTable du target ;
- nombre d'arêtes entrantes et nombre de ResourceID source distincts ;
- bundles source et ResourceID source exacts regroupés par bundle ;
- types BNDL source et streams ;
- références de sources associées au véhicule 435169, à d'autres véhicules ou à des bundles non-véhicule ;
- signaux de provenance mods/ lorsqu'ils sont présents.

Un résumé global par bundle source est aussi généré.

Les classes de référence sont volontairement descriptives :
- cross_vehicle_reference : au moins un bundle source identifie un véhicule différent de 435169 ;
- non_vehicle_bundle_reference : aucun véhicule externe identifié, mais une référence vient d'un bundle non-véhicule ;
- gt_r_vehicle_sources_only : toutes les sources identifiées viennent des bundles VEH_435169 ;
- no_incoming_reference_in_filtered_catalogue : aucune arête entrante filtrée vers ce nœud.

Ces classes sont des indices statiques, pas des décisions automatiques d'ownership. Une référence croisée constitue un indice fort d'usage d'un ResourceID partagé, mais ne prouve pas qu'un package peut remplacer ce payload sans effet de bord. Les présences ResourceTable et références entrantes ne déterminent pas le contexte gagnant du ResourceManager, l'ordre de montage, ni la durée de vie runtime.

Les 47 890 arêtes unresolved restent intactes dans le compact source et sont comptées/validées par l'outil, mais ne sont pas agrégées dans cette passe ciblée sur les 241 nœuds.

## Exécution locale unique — aucune lecture BNDL

Après le pull du dépôt Addon Maker, lancer depuis PowerShell :

~~~powershell
$root = "D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker"
git -C "$root" pull --ff-only origin main
git -C "$root" rev-parse --short HEAD

$archive = "D:\EA\mw2012-research\_publish-dumps-and-other-files\gtr-435169-graph-incoming-edge-provenance-v1.json"
$output = "D:\EA\mw2012-research\_publish-dumps-and-other-files\gtr-435169-incoming-edge-ownership-audit-v1.json"

py -3.11 "$root\research\audit_resource_graph_incoming_ownership.py" --input-archive "$archive" --output "$output"
~~~

Cette commande :
- vérifie par défaut le SHA-256 source exact 42c00db9457ef03e3bfb35fbf4d0ca5adc0ccb68f802099cd33ecda084fffbd6 ;
- lit le compact en streaming, une arête à la fois ;
- vérifie les compteurs totaux et la partition 241/94 ;
- écrit uniquement le rapport compact demandé ;
- ne modifie pas l'archive source et n'ouvre aucun BNDL.

Sortie attendue à vérifier : 167 892 arêtes lues, 120 002 arêtes vers nœuds graph, 47 890 unresolved préservées/non agrégées, 241 cibles auditées. Les nombres de sources/BNDL propres aux 120 002 arêtes seront calculés par le script et ne doivent pas être anticipés à partir des 11 622 / 479 compteurs qui couvrent les 167 892 arêtes complètes.

## Suite

Publier gtr-435169-incoming-edge-ownership-audit-v1.json dans dumps-and-other-files/main, puis reprendre l'analyse distante à partir de ce rapport réduit. La décision d'ownership devra rester conservatrice et séparer :
1. présence du même ResourceID dans une ou plusieurs ResourceTables ;
2. références entrantes depuis d'autres véhicules ;
3. références entrantes depuis bundles globaux/sous-systèmes ;
4. ownership logique du package ;
5. résolution effective dans le ResourceManager.

Aucun nouveau scan BNDL, dump ou test runtime n'est nécessaire pour cette étape.


## Limite d'exécution GitHub Actions — vérifiée

Une tentative a été faite pour exécuter le traitement sur un runner public, avec checkout sparse du dépôt source. Elle échoue avant le lancement Python : dumps-and-other-files est privé et le GITHUB_TOKEN du dépôt Addon Maker ne possède pas accès en lecture à ce dépôt. Les logs du run 52780931173 confirment « Repository not found » pendant le second checkout.

Le workflow temporaire a été supprimé du dépôt (commit 6b90314a76b2fc4d7de1912f9189e7d2c16daeba). Ne pas le réintroduire sans fournir un accès cross-repository autorisé, par exemple un secret/token approprié. Les tests de l'outil lui-même restent verts (CI 52779926070 et 52780073062).

**Conclusion opérationnelle :** l'unique exécution restante doit être faite dans le clone local déjà autorisé, sur le JSON compact de 63,8 MB. Elle ne touche pas au jeu ni aux BNDL. La commande PowerShell ci-dessus est l'unique demande utilisateur nécessaire.
