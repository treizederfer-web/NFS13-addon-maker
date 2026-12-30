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

## Exécution — effectuée dans GitHub Actions, aucun PC requis

L'exécution locale proposée dans la première version de cette procédure est désormais supersédée. Elle avait été nécessaire seulement parce que le connecteur ne pouvait pas renvoyer en une fois le JSON minifié de 63,8 MB. Une tentative sur le runner public Addon Maker ne pouvait pas lire le dépôt privé source.

La voie correcte a été mise en place dans le dépôt privé dumps-and-other-files :
- workflow : .github/workflows/audit-gtr-incoming-ownership.yml ;
- dernier commit du workflow : 5cbb873b4ba2f75e2af7c595884104aaef448334 ;
- le workflow checkout le compact dans son propre dépôt, puis checkout le code public Addon Maker ;
- run 52783672680, run number 6 : **success**, y compris génération et commit du rapport sur main.

**Aucune commande PC, aucun scan BNDL, aucun accès au jeu et aucun test runtime ne sont nécessaires pour refaire cet audit.** Le rapport dérivé est déjà publié dans dumps-and-other-files/main.

### Corrections de robustesse appliquées

Deux défauts rencontrés lors de la première tentative ont été corrigés dans Addon Maker main :
1. La liste des IDs de nœuds du graphe est maintenant dérivée de l'ensemble exact de cibles moins les 94 unresolved IDs, plutôt que des seules clés des tables de provenance. Un nœud sans arête entrante reste ainsi dans le rapport, sans être pris pour un ID manquant.
2. Le lecteur JSON streaming ne perd plus un objet qui se termine exactement à une frontière de bloc de lecture. Les nombres coupés entre deux blocs continuent d'être recomposés.

Tests :
- CI parser/limites de chunks : run 52782844293, success ;
- CI dernière version de l'audit base/mod : run 52783428621, success.

## Suite

Publier gtr-435169-incoming-edge-ownership-audit-v1.json dans dumps-and-other-files/main, puis reprendre l'analyse distante à partir de ce rapport réduit. La décision d'ownership devra rester conservatrice et séparer :
1. présence du même ResourceID dans une ou plusieurs ResourceTables ;
2. références entrantes depuis d'autres véhicules ;
3. références entrantes depuis bundles globaux/sous-systèmes ;
4. ownership logique du package ;
5. résolution effective dans le ResourceManager.

Aucun nouveau scan BNDL, dump ou test runtime n'est nécessaire pour cette étape.


## Limite du runner public — historique, contournée

Le run public initial 52780931173 a échoué avant Python parce que le GITHUB_TOKEN de NFS13-addon-maker ne pouvait pas cloner le dépôt privé dumps-and-other-files (« Repository not found »). Le workflow public temporaire a été supprimé dans le commit Addon Maker 6b90314a76b2fc4d7de1912f9189e7d2c16daeba.

Ce blocage ne s'applique plus : l'audit fonctionne maintenant depuis le workflow exécuté dans le dépôt privé lui-même, qui lit son archive sans token inter-repo privé. Ne pas réintroduire le workflow public.

## Résultat de l'audit entrant — 30 décembre 2026

Rapport complet publié : dumps-and-other-files/gtr-435169-incoming-edge-ownership-audit-v1.json.
- Git blob : 5d0d3fe584467177d0fe681991c762119129650f ;
- taille : 10 139 439 octets ;
- archive source vérifiée par SHA-256 42c00db9457ef03e3bfb35fbf4d0ca5adc0ccb68f802099cd33ecda084fffbd6.

Résumé :
- 167 892 arêtes d'entrée totales dans l'archive source ;
- 120 002 arêtes vers 241 IDs de nœuds ; 47 890 arêtes vers 94 unresolved restent conservées mais non agrégées ;
- 237/241 nœuds avec une ou plusieurs références entrantes ; quatre sans référence entrante ;
- 10 735 ResourceID sources distincts et 478 BNDL sources distincts ;
- 55 cibles ont au moins une référence cross-vehicle provenant du jeu de base, depuis 103 véhicules vanilla distincts ;
- 86 cibles supplémentaires ont des références cross-vehicle provenant uniquement de mods, depuis 14 IDs véhicule mod distincts ;
- sur le jeu de base seul : 55 cross-vehicle, 182 références venant uniquement de VEH_435169, quatre racines sans référence entrante dans le catalogue.

### Cinq SamplerState fortement partagés

Les cinq nœuds SamplerState (BNDL type 0x007) du graphe HI/LO ont tous des références entrantes depuis d'autres véhicules vanilla :

| ResourceID | Arêtes entrantes | BNDL source / copies ResourceTable | Véhicules vanilla externes |
|---|---:|---:|---:|
| 0x000000000A6A777F | 80 066 | 403 | 103 |
| 0x000000002F914FD5 | 27 466 | 400 | 103 |
| 0x000000002E0D7D60 | 393 | 212 | 103 |
| 0x000000006DD82A74 | 393 | 212 | 103 |
| 0x000000009A8CB689 | 213 | 213 | 100 |

Les deux premiers représentent ensemble 107 532 des 120 002 références vers les nœuds du graphe (~89,6 %). Ils sont présents dans de nombreux BNDL VEHICLES et HAWAII, plus des bundles global, gameplay, characters, EN_US et mods. Il s'agit des meilleurs candidats game-shared de ce profil GT-R. L'audit ne compare toutefois pas les payloads de toutes leurs copies et ne révèle pas le gagnant ResourceManager : ne pas les canonicaliser ou réécrire sur cette seule preuve.

### Quatre racines sans arête entrante

Le document GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md identifie ces IDs comme racines :
- 0x010000000006A3E1 — Genesys.Gen.VehicleComponent ;
- 0x010000020006A3E1 — Genesys.Gen.RaceCarPhysicalDefinition ;
- 0x010100010006A3E1 — VehicleGraphicsSpec HI ;
- 0x010200010006A3E1 — VehicleGraphicsSpec LO.

Le compact entrant ne crée pas de clé de provenance pour un ID sans arête ; l'audit marque désormais explicitement la provenance de ces quatre cibles comme indisponible dans cette projection. Leur absence d'arête entrante est normale pour ces racines, et ne signifie ni ressource manquante ni absence d'ownership.

### Portée / limites de preuve

Les chemins source identifient les véhicules lexicalement via VEH_<id>. Les références entrantes et présences ResourceTable sont des preuves statiques de réutilisation/référencement, pas de l'ordre de montage, du payload gagnant ni de l'ownership légal/fonctionnel d'un package. La frontière game_shared/package_owned reste à finaliser après inspection des payloads divergents et reverse de ResourceManager/contexts.

Prochaine recherche statique : priorité ResourceManager et montage des trois bundles SHADERS.BNDL / SHADERS0.BNDL / SHADERS1.BNDL pour les 13 Shader 0x053 et 25 VertexProgramState 0x004 à variantes vanilla. Aucun nouveau test PC n'est requis à ce stade.
