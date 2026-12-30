# NFS13 PE32 — triage des chaînes de bundles SHADERS / BNDL (30 décembre 2026)

## Objectif

Préparer une voie de recherche statique sans opération sur le PC utilisateur afin de localiser dans le dump PC déjà publié les éventuelles chaînes littérales de noms de bundles, notamment SHADERS.BNDL, SHADERS0.BNDL et SHADERS1.BNDL, puis leurs références statiques.

L'IDA MCP de la session a temporairement répondu HTTP 429 au probe SSE. Cette voie alternative ne remplace pas l'IDB ni un désassemblage complet ; elle fournit un inventaire de chaînes et des candidats xref pour cibler l'analyse ensuite.

## Outil

Addon Maker main :
- research/inspect_pe_shader_bundle_references.py ;
- tests/test_pe_shader_bundle_references.py.

Le parseur :
- valide MZ / PE, PE32, machine i386 ;
- lit ImageBase et la table des sections ;
- extrait les strings ASCII et UTF-16LE contenant SHADERS, BNDL ou .BNDL ;
- convertit offsets fichier en VA ;
- cherche les références absolues 32-bit vers la VA dans les sections exécutables ;
- détecte les cellules de pointeur en sections lisibles non exécutables, puis les références code vers ces cellules ;
- conserve les bytes autour des références comme preuve brute.

Le script est en lecture seule vis-à-vis du binaire. Il n'interprète pas les bytes comme instructions, n'identifie pas la fonction appelante, ne reconstruit pas un call graph et ne prouve aucune priorité de montage.

## Source

Binaire archivé : dumps-and-other-files/NFS13_dump.exe.
Blob connu : 730eb908cb730cde52ae6d102c2240b1e38d66b9.
Taille connue : 14 529 536 octets.

Le workflow de triage doit s'exécuter dans le dépôt privé dumps-and-other-files pour accéder au binaire, puis checkout le code public Addon Maker. Le dump source reste inchangé.

## Lecture des résultats

- Une chaîne trouvée prouve seulement qu'une occurrence littérale existe dans le dump.
- Une référence absolue 32-bit est un xref candidat : elle peut être un immediate, une donnée incorporée ou un vrai pointeur.
- Une cellule de pointeur en .rdata plus un xref code à cette cellule forme une piste indirecte, pas une preuve d'appel.
- Zéro chaîne SHADERS ne prouve pas l'absence de chargement : chemins générés, hashes, tables externes, noms compressés ou enumeration de répertoires restent possibles.
- Pour toute piste utile, confirmer les instructions et les fonctions dans IDA/Ghidra, puis remonter les callers vers la création/initialisation ResourceManager et ses contexts.

## Suite

Si des références vers SHADERS*.BNDL sont trouvées, relever les VAs / bytes et identifier le site instructionnel. Ensuite, désassembler le caller et les fonctions de montage/registration. Si aucune chaîne n'est trouvée, passer aux chaînes plus génériques (.BNDL, BNDL, bundle) et à l'analyse du chargement par registry/manifest, sans conclure que les noms ne sont pas utilisés.
