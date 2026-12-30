# VehiclePaint / VehicleColourPalette — constructeur Genesys v1 (specification statique)

Date: 2026-12-29  
Statut: **specification documentée, aucun constructeur implémenté et aucune validation en jeu**.  
Cible: Addon Maker `genesys.py` et writer BND2 `bndl.py`.

Cette spécification vise le premier package ADDON autonome qui possède son propre `VehiclePaint` et son propre `VehicleColourPalette`. Elle décrit une construction **template-preserving** sûre. Elle ne prétend pas définir un matériau neutre PBR depuis zéro : plusieurs champs de matériau restent sémantiquement opaques et doivent être copiés depuis un template validé.

## 1. Résumé décisionnel

- Un objet `VehiclePaint` est une GenesysObject BNDL `type_id=0x015`, liée au GenesysType `0x0100000000002AA7` (`schema_id=0xACC8E627`, taille déclarée `0xB0`).
- Un objet `VehicleColourPalette` est une GenesysObject BNDL `type_id=0x015`, liée au GenesysType `0x0100000000002AA0` (`schema_id=0x9C491DF2`, taille déclarée `0x1C`).
- Le premier jalon utilise **une peinture dans la liste primaire** et aucune entrée secondaire : `+0x19=1`, `+0x18=0`.
- Le premier élément primaire est le fallback natif de peinture quand la sélection courante ne correspond à aucune peinture et que la liste secondaire est vide. C'est confirmé par le chemin PC `sub_594560`, après validation par `sub_584EA0`.
- `VehiclePaint+0x74` (`GameChangerID`) est la clé de sélection 32 bits à mettre dans HSM `row+0x70`. Elle est distincte du ResourceID BNDL 64 bits.
- `VehiclePaint+0x70` (`Display_Texture`) référence une image UI globale. La null-safety n'est pas prouvée : v1 exige un identifiant non nul qui résout vers une image valide sous `UI/IMAGES/STREAMED`. **Il n'est pas nécessaire de copier l'image dans le BNDL du véhicule** lorsque la ressource UI globale existe déjà.
- V1 clone un template vanilla vérifié et ne réinitialise pas les scalaires/enums inconnus. La création d'un matériau PBR neutre de zéro et l'édition libre des finitions restent hors contrat v1.

## 2. Limite de l'échantillonnage multi-véhicule

Les payloads bruts disponibles dans le dossier de recherche actuel sont les six ressources `VehiclePaint` du GT-R Egoist `435169`, extraites depuis les BNDL HI et LO. Les six payloads HI/LO sont identiques. Les autres BNDL vanilla n'étaient pas présents dans les dépôts/fichiers de recherche accessibles lors de cette passe.

Le dépôt externe [47PADO47/nfs-mw — chameleon-customization.md](https://github.com/47PADO47/nfs-mw/blob/main/docs/formats/chameleon-customization.md) documente un inventaire de 443 enregistrements `VehiclePaint` de 93 voitures et des statistiques agrégées. Il ne contient pas les payloads bruts multi-véhicules dans le dépôt inspecté. Il identifie également des peintures partagées entre voitures : par exemple, le ResourceID bas `0x0012462A` est référencé dans un groupe de couleur de la Veyron Super Sport sous le nom de pack `SILVER METALLIC`. Cela établit un cas de réutilisation inter-véhicule, mais pas une comparaison octet par octet entre deux BNDL vanilla indépendants.

**Conclusion de méthode :** les valeurs exactes ci-dessous couvrent six peintures vanilla du GT-R, avec teintes diverses. Les noms de teinte entre parenthèses sont des descriptions dérivées des couleurs diffuse converties en sRGB, pas des noms PaintPack officiels. Les agrégats 443/93 du dépôt externe sont des indices complémentaires, pas un remplacement de l'analyse des payloads bruts d'autres voitures. La comparaison multi-véhicule complète reste une tâche statique ouverte et ne doit pas être déclarée terminée.

## 3. Sémantique des six vecteurs inline

Le chargeur PC `sub_58EDD0` copie les champs depuis `VehiclePaint` vers un état de rendu. La fonction de calcul suivante `sub_585E30` consomme ensuite cet état. Les getters UI de couleur lisent aussi les vecteurs.

| Offset | Type | Nom / rôle établi | Preuve / limites |
|---|---|---|---|
| `+0x10` | `float4` | `DirtColour` | Nom confirmé par le registre de noms Genesys; `sub_58EDD0` ne le copie que si `VehicleComponent+0x93` est actif. |
| `+0x20` | `float4` | `DustColour` | Même condition que `+0x10`; sinon le chargeur place un vecteur nul dans l'état matériau. |
| `+0x30` | `float4` | Couleur diffuse principale, RGB linéaire + alpha | Confirmé par le chargeur PC et les getters de swatch. |
| `+0x40` | `float4` | Couleur secondaire/pearlescent de swatch | Le getter UI `sub_8717B0` la lit directement; 442/443 enregistrements de l'inventaire externe sont signalés à zéro. |
| `+0x50` | `float4` | Couleur specular | Copiée dans l'état de rendu par `sub_58EDD0`. La valeur est une couleur, pas un simple curseur métallique. |
| `+0x60` | `float4` | Deuxième diffuse / flake channel | Copiée dans l'état de rendu; le getter UI calcule aussi la swatch principale à partir de la moyenne de `+0x30` et `+0x60` (clamp 0..1, ×255, sans conversion gamma dans ce calcul). |

Important : ces six canaux ne sont pas interchangeables. En particulier, `+0x40` est la donnée secondaire/pearlescente distincte, tandis que `+0x60` participe à la deuxième diffuse/flake channel et au calcul de la swatch principale. Il n'existe pas de preuve qui permette de remplacer tous les vecteurs par `(0,0,0,1)` pour un matériau « neutre ».

### 3.1 Valeurs exactes des six peintures GT-R

Toutes les valeurs sont des `float32` extraites des chunks HI/LO. La couleur sRGB entre parenthèses est une conversion de `+0x30` (RGB linéaire), arrondie au byte le plus proche.

**DirtColour `+0x10` commun aux six :**

`(0.132868320, 0.111932427, 0.097587347, 0.831601739)`

| ResourceID | Diffuse `+0x30` (linéaire RGBA) | sRGB dérivé | Description indicative |
|---|---|---:|---|
| `0x0100000000124627` | `(0.577580452, 0.603827357, 0.558340371, 1)` | `(200,204,197)` | argent / blanc cassé |
| `0x0100000000124660` | `(0.291770637, 0.003346536, 0.008023193, 1)` | `(147,11,22)` | rouge sombre |
| `0x010000000012465F` | `(0.637596846, 0.376262128, 0.022173885, 1)` | `(209,165,41)` | or / jaune |
| `0x0100000000163210` | `(0.001821162, 0.021219010, 0.072271854, 1)` | `(6,40,76)` | bleu foncé |
| `0x010000000012462A` | `(0.127437681, 0.119538426, 0.132868320, 1)` | `(100,97,102)` | gris |
| `0x0100000000124661` | `(0.039546236, 0.039546236, 0.039546236, 1)` | `(56,56,56)` | charbon / noir |

**DustColour `+0x20` :**

- `0x0100000000124627`: `(0.107023105, 0.097587348, 0.076185383, 0.879905403)`
- `0x0100000000124660`, `0x010000000012465F`, `0x0100000000163210`, `0x010000000012462A`: `(0.686685324, 0.630757153, 0.473531485, 0.850665629)`
- `0x0100000000124661`: `(0.278894275, 0.258182853, 0.194617838, 0.956140339)`

**Canal secondaire `+0x40` :** `(0,0,0,0)` sur les six peintures GT-R inspectées.

**Specular `+0x50` :**

- Cinq peintures : `(0.001214108, 0.001214108, 0.001214108, 1)`
- Bleu `0x0100000000163210` : `(0.068478167, 0.068478167, 0.068478167, 1)`

**Deuxième diffuse / flake `+0x60` :**

- `0x0100000000124627`: `(0.001821162, 0.002124689, 0.002124689, 1)`
- `0x0100000000124660`: `(0.262250662, 0.009134059, 0.013702083, 1)`
- `0x010000000012465F`: `(0.002124689, 0.001517635, 0, 1)`
- `0x0100000000163210`: `(0.003035270, 0.033104766, 0.132868320, 1)`
- `0x010000000012462A`: `(0.376262128, 0.376262128, 0.376262128, 1)`
- `0x0100000000124661`: `(0.046665087, 0.046665087, 0.046665087, 1)`

L'inventaire externe 443 records rapporte également une distribution très déséquilibrée de `+0x50` (394 enregistrements autour de 0.0012141, 29 autour de 0.279, 14 autour de 0.0684782) et seulement un `+0x40` non nul. Ces statistiques indiquent une distribution globale, mais ne remplacent pas des chunks bruts pour des valeurs précises d'autres véhicules.

## 4. Champs scalaires et enums

Le chargeur `sub_58EDD0` lit les huit flottants `+0x7C..+0x98` et les recopie dans l'état matériel :

| Champ VehiclePaint | Type | Destination d'état dans `sub_58EDD0` |
|---|---|---|
| `+0x7C` | f32 | `state+0xBC` |
| `+0x80` | f32 | `state+0xB8` |
| `+0x84` | f32 | `state+0xB4` |
| `+0x88` | f32 | `state+0xB0` |
| `+0x8C` | f32 | `state+0xAC` |
| `+0x90` | f32 | `state+0xA8` |
| `+0x94` | f32 | `state+0xA4` |
| `+0x98` | f32 | `state+0xA0` |

Ces valeurs sont donc des paramètres actifs du matériau, pas du padding. Le désassemblage consulté ne permet cependant pas d'attribuer de façon sûre un nom public/unité à chacun des huit scalaires. Les constantes restent consommées/interpolées par les mises à jour de l'état de rendu. **Aucune valeur par défaut arbitraire ou zéro-init n'est autorisée.**

Les noms de champ et le comportement connu des deux derniers champs :

| Offset | Type | Champ | Sémantique démontrée / inconnue |
|---|---|---|---|
| `+0x9C` | i16 | `PaintColour` | `sub_833BA0` lit un entier signé et `sub_8339F0` l'utilise comme discriminant pour rechercher des entrées/ressources associées dans deux tables. Les valeurs 0..7 observées correspondent souvent aux familles noir, argent, gris, vert, rouge, orange, jaune/or, bleu, mais cette correspondance est explicitement une hypothèse de famille, pas une table de noms démontrée. |
| `+0x9E` | u16 | `Type` | Valeurs observées 0 et 1. Le dépôt d'analyse externe les appelle solid/metallic, tout en marquant le nom des deux valeurs comme non confirmé. Le PC natif utilise un enum/typed field; aucune preuve ne permet d'en faire le canal PBR metalness. |
| `+0xA0` | u8 | `ExpungeCityscape` | Nom de champ retrouvé dans le registre Genesys. Fonction sémantique non établie; préserver. |
| `+0xA1` | u8 | hash non résolu `0x6A83DC34` | Valeur 1 sur les six exemples; sémantique non établie; préserver. |

Valeurs exactes dans les six GT-R :

| ResourceID bas | Scalaires `+0x7C,+0x80,+0x84,+0x88,+0x8C,+0x90,+0x94,+0x98` | `PaintColour` | `Type` | `+0xA0` | `+0xA1` |
|---|---|---:|---:|---:|---:|
| `0x00124627` | `0.5, 0.033104766, 0, 0.002, 0.111801244, 0, 1, 0` | 1 | 0 | 0 | 1 |
| `0x00124660` | `0.25, 0.009721218, 0, 0.002, 0.111801244, 0.2, 1, 0.5` | 4 | 1 | 1 | 1 |
| `0x0012465F` | `0.5, 0.019382361, 0, 0.002, 0.111801244, 0, 1, 0` | 6 | 0 | 1 | 1 |
| `0x00163210` | `0.35, 0.026241222, 0, 0.009134059, 0.111801244, 0.38, 1, 0.574` | 7 | 1 | 1 | 1 |
| `0x0012462A` | `0.25, 0.019382361, 0, 0.002, 0.112, 0.25, 1, 0.574` | 2 | 1 | 1 | 1 |
| `0x00124661` | `0.5, 0.033104766, 0, 0.002, 0.111801244, 0, 1, 0` | 0 | 1 | 1 | 1 |

## 5. Display_Texture (+0x70) — sécurité UI

Le nom Genesys de `+0x70` est `Display_Texture`. Les six valeurs du GT-R sont :

`0x001B8B5A, 0x001B8B61, 0x001B8B59, 0x001B8B84, 0x001B8B5B, 0x001B8B82`

Le scan des imports globaux les résout comme ressources image de type BNDL `0x001` sous `UI/IMAGES/STREAMED`. Le code PC étudié ne lit pas directement ce champ dans :
- la résolution de la peinture courante `sub_58B9A0`;
- le chargement du matériau `sub_58EDD0`;
- le validateur/default palette `sub_584EA0` / `sub_594560`;
- les getters de sélection/nom (`GameChangerID +0x74`, `Name +0x78`);
- les getters de swatch principaux (`+0x30` et `+0x60`) et pearlescent (`+0x40`).

Aucun consommateur direct supplémentaire n'a été démontré dans les callsites PC analysés. Cela **ne prouve pas** que `Display_Texture=0` est null-safe dans l'ensemble du framework UI ou de tous les écrans. Les peintures vanilla échantillonnées utilisent un identifiant valide non nul.

**Politique v1 :**
- rejeter `Display_Texture=0`;
- conserver le champ non nul du template ou autoriser une autre clé d'image globale validée;
- vérifier que cette clé existe sous `UI/IMAGES/STREAMED` et est une ressource image de type `0x001`;
- ne pas ajouter l'image au BNDL véhicule : il s'agit d'une référence d'image globale partagée, pas d'un import objet `VehiclePaint` à dupliquer dans le package.

## 6. Spécification exacte des objets Genesys

### 6.1 En-tête d'une GenesysObject

Le chunk 0 d'un objet contient :
- à `+0x00`, le slot handle de 8 octets pour l'import de son GenesysType;
- à `+0x08`, un DWORD d'en-tête (son interprétation exacte doit être établie par type de ressource);
- à partir de `+0x0C`, les champs déclarés du schéma.

Dans les exemples VehiclePaint et VehicleColourPalette inspectés, le DWORD `+0x08` de l'objet est égal au DWORD correspondant du descripteur GenesysType (`0xACC8E627` et `0x9C491DF2`). **Cette égalité n'est pas universelle :** le VehicleComponent GT-R `0x010000000006A3E1` est explicitement associé par son import de slot `+0x00` au GenesysType ResourceID `0x0100000000002AA1`, nommé `Genesys.Gen.VehicleComponent` par TypeDatabase/ResourceGraph, alors que le DWORD `+0x08` de l'instance vaut `0xBEBA99CB` et celui du payload du descripteur vaut `0xD7249543`. Le slot d'import explicite reste la preuve de relation au type; ne pas rejeter cette relation ni déduire une identité de schéma universelle à partir du seul DWORD `+0x08`. Préserver ce DWORD opaque si sa sémantique n'est pas connue.

Le slot handle est représenté par une entrée d'import BNDL dont le champ `raw_offset` a le bit haut : `0x80000000 | handle_offset`. Ne pas écrire le ResourceID complet dans les huit octets de handle dans le chunk; le ResourceID est porté par la table d'import de 16 octets.

### 6.2 VehiclePaint — objet template-preserving

| Propriété BNDL | Valeur v1 |
|---|---|
| `resource_id` | nouveau ResourceID 64 bits unique, commun au HI et au LO du package |
| `type_id` | `0x015` (GenesysObject) |
| `stream` | préserver le stream du template; le GT-R inspecté utilise `3` |
| `import_offset` | `0xB0` |
| `import_count` | `1` |
| chunk 0 | `0xC0` octets dans le template inspecté |
| import à offset 0 | schema ResourceID `0x0100000000002AA7`, `raw_offset=0x80000000`, padding 0 |
| header `+0x08` | schema_id `0xACC8E627` |

Construction v1 :
1. Cloner un objet vanilla vérifié `VehiclePaint` (type `0x015`, import de schéma `0x2AA7`, chunk0 `0xC0), sans effacer les octets inconnus.
2. Allouer un nouveau ResourceID 64 bits et un nouveau `GameChangerID` 32 bits pour `+0x74). Le `GameChangerID` doit être unique dans la palette ADDON et ne doit pas être supposé égal au low DWORD du ResourceID, même si les six échantillons GT-R suivent cette égalité.
3. Conserver un `Display_Texture` non nul à `+0x70`, vérifié comme image globale existante. Le premier template GT-R observé utilise `0x001B8B5A`.
4. Conserver `Name +0x78 = 0) par défaut (c'est la valeur des 443 records inventoriés; les noms de livery affichés sont fournis par les PaintPacks/text tables).
5. V1 conserve strictement les six vecteurs, les huit scalaires, `PaintColour`, `Type`, `ExpungeCityscape`, `+0xA1` et tout champ non décodé du template. **Pas de zero-init, pas de construction PBR from-scratch et pas d'override RGB générique dans cette première version.**
6. Insérer une nouvelle table d'import à `0xB0) avec l'unique import de schéma. Les autres chunks restent ceux du template (les exemples inspectés n'utilisent que chunk0).

Un template de départ utilisable pour un baselining clair/argent est le GT-R `0x0100000000124627` (diffuse linéaire `0.577580452,0.603827357,0.558340371`, sRGB dérivé `200,204,197`, `Type=0`, `PaintColour=1`, `Display_Texture=0x001B8B5A`). Il s'agit d'une peinture template-preserving, pas d'une définition « neutre » démontrée. Un vrai matériau neutre from-scratch reste bloqué par la sémantique des huit scalaires, de `Type`, de `PaintColour` et des flags.

### 6.3 VehicleColourPalette — une peinture primaire, aucune ColourGroup

Le schéma `0x2AA0` a taille `0x1C) et les champs suivants :

| Offset | Champ | Valeur v1 |
|---|---|---|
| `+0x0C` | `GameChangerID` de la palette (UniqueId) | nouvel identifiant explicite unique; le sample l'aligne sur le low DWORD du ResourceID mais le builder garde ces domaines séparés |
| `+0x10` | pointeur/offset du tableau primaire `VehiclePaint` | `0x1C` |
| `+0x14` | pointeur/offset de la liste secondaire `ColourGroup` | `0x24` (liste vide) |
| `+0x18` | nombre de groupes secondaires | `0` |
| `+0x19` | nombre de peintures primaires | `1` |
| `+0x1A..+0x1B` | padding / réservé | zéro, selon le layout inspecté |

Layout du chunk 0 v1, taille totale `0x50` :

| Range | Contenu |
|---|---|
| `0x00..0x0B` | header GenesysObject; schema import handle à 0, schema_id `0x9C491DF2` à +8 |
| `0x0C..0x0F` | palette GameChangerID |
| `0x10..0x13` | offset relatif `0x1C` vers le tableau primaire |
| `0x14..0x17` | offset relatif `0x24` vers la liste secondaire vide |
| `0x18` | 0 groupes secondaires |
| `0x19` | 1 peinture primaire |
| `0x1A..0x1B` | padding |
| `0x1C..0x23` | slot handle de 8 octets vers le VehiclePaint |
| `0x24..0x2B` | emplacement de la liste secondaire vide |
| `0x2C..0x2F` | alignement zéro jusqu'à `0x30` |
| `0x30..0x4F` | deux entrées d'import BNDL de 16 octets chacune |

Entrées exactes d'import pour la palette :
- `(resource_id=0x0100000000002AA0, raw_offset=0x80000000, padding=0)` — le schéma.
- `(resource_id=<defaultVehiclePaintResourceId>, raw_offset=0x8000001C, padding=0)` — le slot de peinture à `+0x1C).

Le Resource record doit donc utiliser `import_offset=0x30), `import_count=2), `type_id=0x015), chunk0 size `0x50). Le stream est conservé depuis les ressources équivalentes; le sample GT-R utilise `3`.

La disposition est dérivée du sample à six paints (table primaire à `0x1C), de l'alignement 16 octets observé pour la table d'import et du contrat de handle BNDL. Elle doit devenir un test unitaire + read-back Addon Maker avant d'être considérée comme validée par le sérialiseur. Il ne s'agit pas d'une validation en jeu.
### 6.3.1 Échantillon réel à six peintures — validation du layout primaire variable

Un artefact read-only supplémentaire a été extrait du même couple BNDL GT-R HI/LO : workflow run 52445456471, artifact gtr-435169-palette-payloads, ID 18112474766, ZIP SHA-256 67de10e49f7951572c3ea3a6009d78fa7e0edfec39075c0850baf2837d067fbf, expiration 28 janvier 2027. Le crosswalk détaillé et les SHA des onze chunks sont publiés dans [GTR_435169_PALETTE_PAYLOAD_CROSSWALK_2026-12-30.md](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/GTR_435169_PALETTE_PAYLOAD_CROSSWALK_2026-12-30.md).

L'objet VehicleColourPalette réel du GT-R est :
- ResourceID 0x010000000006A408, type BNDL 0x015, stream 3;
- chunk0 0xC0, import_offset=0x50, import_count=7;
- schema import 0x0100000000002AA0, puis six Paint imports;
- GameChangerID +0x0C=0x0006A408 (égal au low32 du ResourceID dans cet échantillon);
- offset du tableau primaire +0x10=0x1C, offset du tableau secondaire +0x14=0x4C;
- +0x18=0 ColourGroups et +0x19=6 peintures primaires.

Les six slots 8-octets sont à +0x1C,+0x24,+0x2C,+0x34,+0x3C,+0x44 et pointent respectivement vers :
0x0100000000124627, 0x0100000000124660, 0x010000000012465F, 0x0100000000163210, 0x010000000012462A, 0x0100000000124661.
Les six VehiclePaint sont chacun un objet BNDL 0x015, stream 3, chunk0 0xC0, avec un seul import de schéma 0x0100000000002AA7 à raw_offset=0x80000000.

Le schéma Palette 0x2AA0 confirme que +0x10 est un tableau de handles Paint (élément 8 octets, count_pointer 0x94 → +0x19) et que +0x14 est le tableau de ColourGroup (élément 0x28, flags 0x19, count_pointer 0x78 → +0x18). Cela corrobore les deux octets de count du layout v1.

Pour le seul cas ColourGroup count=0, les deux profils disponibles concordent avec la règle :
- tableau primaire à 0x1C, 8 octets par Paint;
- slot de liste secondaire vide de 4 octets après ce tableau;
- import_offset = align16(0x20 + 8*N);
- import_count = 1 + N (schema + N Paint);
- taille chunk0 = import_offset + 16*(1+N).

Vérifications :
- N=1 : offset 0x30, 2 imports, chunk0 0x50 (layout minimal v1);
- N=6 : offset 0x50, 7 imports, chunk0 0xC0 (payload source réel).

Cette règle est une dérivation statique pour les palettes sans ColourGroup, **pas encore une implémentation/writer validée**. Ajouter des fixtures unitaires N=1 et N=6 et un read-back indépendant avant d'activer le builder. Le layout d'un tableau ColourGroup non vide reste hors v1.

Le graphe v3 place l'objet 0x010000000006A3E1 comme propriétaire entrant du Palette à import offset 0x1C; le Palette possède à son tour les six Paint aux offsets ci-dessus. Le GCID propre à l'objet Component est lu à +0x5C=435169 et correspond au low32 de son ResourceID. Le DWORD Component +0x08 reste opaque selon la réserve de la section 6.1.

HI et LO contiennent les mêmes onze chunks payload octet pour octet. Ce sous-graphe Palette/Paint n'importe aucun des 94 ResourceID unresolved du rapport GT-R (zéro collision full ResourceID et zéro collision low32). Ce constat est limité à cette branche et ne classe pas l'ownership globale des 94 targets.


### 6.4 Liste secondaire ColourGroup (hors v1)

Le schéma indique que `VehicleColourPalette+0x14` est un pointeur vers tableau à éléments/pointeurs de type `0x010000000010E329` (Genesys `ColourGroup`), taille d'élément `0x28). Le reverse externe `47PADO47/nfs-mw` documente dans un groupe les handles de deux paints à `+0x0C) et `+0x14), et un group ID à `+0x24). Le format complet des allocations/import slots d'une ou plusieurs ColourGroup reste à valider indépendamment. Le constructeur v1 laisse `+0x18=0) et n'émet aucune ColourGroup.

## 6.5 FieldSchema exact du PC retail — à utiliser dans TypeDatabase

La relecture du chunk0 du GenesysType `0x0100000000002AA7` (HI et LO, 1024 octets) donne les types exacts suivants. Les types ne sont pas déduits seulement de la taille des champs :

| Range / offset | Field hash | Type ResourceID | Size / alignment | Flags / storage |
|---|---:|---|---|---|
| `+0x10` | `0x98E122F0` DirtColour | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x20` | `0xA64332CE` DustColour | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x30` | `0x9DA3C1DC` | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x40` | `0xAFE77A43` | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x50` | `0x19F88A2D` | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x60` | `0xDA86606A` | `0x0000000028209F12` | `0x10 / 16` | inline |
| `+0x70` | `0xED6F3C90` Display_Texture | `0x00000000B92285F2` | `0x4 / 4` | inline UniqueId |
| `+0x74` | `0x655D3F5F` GameChangerID | `0x00000000B92285F2` | `0x4 / 4` | inline UniqueId |
| `+0x78` | `0x4E616D65` Name | `0x00000000B92285F2` | `0x4 / 4` | inline UniqueId |
| `+0x7C..+0x98` | eight distinct hashes | `0x00000000530A6D87` | each `0x4 / 4` | inline typed scalar |
| `+0x9C` | `0x3CA4110C` PaintColour | `0x01000000000031F6` | `0x2 / 2` | inline enum-typed field |
| `+0x9E` | literal field name `Type` (hash `0x54797065`) | `0x01000000000031F0` | `0x2 / 2` | inline enum-typed field |
| `+0xA0` | `0xB7CC0017` ExpungeCityscape | `0x000000005246D78C` | `0x1 / 1` | inline byte |
| `+0xA1` | `0x6A83DC34` (name not resolved) | `0x000000005246D78C` | `0x1 / 1` | inline byte |

The 2-byte values `PaintColour` and `Type` are true enum-typed schema members with their own GenesysType imports; their serialized values 0/1 and 0..7 are not license to infer enum labels. A builder must preserve the template's valid values unless the enum schemas `0x01000000000031F6` and `0x01000000000031F0` have been parsed and their allowed enumerants proven.

The eight scalar fields share a 4-byte type ResourceID `0x530A6D87` but have separate field hashes. The native loader maps them into eight different material-state slots. No readable field names or units have been established. A constructor that edits them must wait for type-name and shader-consumer analysis.

The same schema-table inspection confirms the exact VehicleColourPalette fields:
- `+0x0C`: `GameChangerID` hash `0x655D3F5F`, type `UniqueId` ResourceID `0xB92285F2`, size 4.
- `+0x10`: primary paint array, type ResourceID `0xB3FE48A`, element size 8, flags `0x09` (pointer → array), count-property pointer `0x94` linking to object count byte `+0x19`.
- `+0x14`: secondary ColourGroup array, type ResourceID `0x010000000010E329`, element size `0x28`, flags `0x19` (pointer → array → pointer), count-property pointer `0x78` linking to object count byte `+0x18`.
- `+0x18`: secondary-group count byte; `+0x19`: primary-paint count byte.

The one-paint palette layout in section 6.3 is consistent with those field flags/count links. The new builder must call `TypeDatabase.resolve_array_count_field` for both array fields and assert the resulting count-field offsets; it should not hardcode the count relationship without schema validation.


## 7. Contrat manifest proposé

Exemple de champs requis pour la peinture par défaut :

```json
{
  "defaultVehiclePaintResourceId": "0x0100000000ABCDEF",
  "defaultVehiclePaintSelectionId": 2000000100,
  "defaultVehiclePaintDisplayTextureId": "0x001B8B5A",
  "vehicleColourPaletteResourceId": "0x0100000000ABCDE0",
  "vehicleColourPaletteGameChangerId": 2000000101,
  "paintConstruction": {
    "mode": "template-preserving",
    "templateResourceId": "0x0100000000124627",
    "templateBundleVehicleId": 435169
  }
}
```

Les valeurs d'exemple ne sont pas des IDs alloués; elles illustrent le type/format attendu. Les ResourceIDs sont des chaînes hexadécimales 64 bits. Les GameChangerIDs sont des entiers uint32. Le builder vérifie :
- l'objet paint existe en HI et LO sous le ResourceID complet;
- son BNDL type est `0x015) et son import schema est `0x0100000000002AA7);
- son `GameChangerID +0x74) égale `defaultVehiclePaintSelectionId);
- `Display_Texture +0x70) est non nul et résout dans le catalogue UI global;
- le paint est membre du tableau primaire de la palette package-owned;
- la palette et son GameChangerID `+0x0C) existent et sont identiques en HI/LO.

## 8. Intégration Addon Maker / genesys.py — exigences

Le futur builder doit s'appuyer sur `TypeDatabase`/les `FieldSchema` pour valider types, offsets, tailles et `count_pointer`; ne pas maintenir une seconde table d'offsets arbitraire sans tests de cohérence.

API de conception (nom indicatif, non implémentée) :

```python
build_vehicle_paint_resource(
    template: Resource,
    *,
    resource_id: int,
    game_changer_id: int,
    display_texture_id: int | None = None,
) -> Resource

build_single_paint_palette_resource(
    *,
    resource_id: int,
    palette_game_changer_id: int,
    paint_resource_id: int,
    stream: int,
) -> Resource

attach_palette_to_vehicle_component(
    component: Resource,
    *,
    palette_resource_id: int,
) -> None
```

Validations obligatoires :
- exactement un import schema à l'offset 0 dans VehiclePaint et VehicleColourPalette;
- internal schema_id header correct (`0xACC8E627` et `0x9C491DF2`);
- offsets/valeurs `+0x10/+0x14/+0x18/+0x19) conformes à la palette simple;
- import handle 0x80000000 au schema et 0x8000001C à la peinture;
- BNDL `import_offset/import_count) et taille de chunk cohérents;
- aucune collision de ResourceID/GCID, ni dans HI/LO ni avec les ressources déjà installées;
- HI/LO identiques en ResourceID, stream, schéma, payload, imports et tableau primaire;
- composant `VehicleComponent+0x1C) réécrit vers la palette ADDON;
- bundle réouvert avec `Bundle.from_bytes`/ `save(verify=True)` et graphe imports relu indépendamment.

Ne pas publier de package si un seul edge obligatoire est absent, si un handle pointe hors chunk, si un compte de tableau est incohérent, si l'image Display_Texture ne résout pas, ou si HI/LO divergent.

## 9. Décisions non prises / prochaines limites statiques

1. **Comparaison raw multi-véhicule : incomplète.** Obtenir au moins un autre BNDL HI/LO vanilla avec payloads VehiclePaint bruts pour valider que les distributions GT-R et les valeurs d'enum/scalaires sont représentatives. Les seules données externes 443/93 disponibles sont agrégées.
2. **Scalaires +0x7C..+0x98 : noms/unités inconnus.** Ils sont actifs et mappés dans l'état de rendu; il faut encore tracer leurs consommateurs jusqu'aux paramètres shader si l'on veut autoriser leur édition.
3. **Type +0x9E / PaintColour +0x9C :** valeurs connues, noms/familles encore partiellement hypothétiques. V1 les préserve.
4. **Display_Texture=0 :** aucun consommateur PC direct observé dans les chemins de peinture décodés, mais aucune preuve de null safety globale. V1 exige non nul.
5. **Matériau neutre from-scratch : non défini.** Le template argent `0x0100000000124627` est une seed sûre pour un clone package-owned, pas un preset PBR neutre universel.
6. **ColourGroup / palettes bicolores : hors v1.** Seule la palette primaire à un élément est spécifiée ici.

Aucune modification de `genesys.py` n'est faite par ce document. Aucune instrumentation, aucun test en jeu et aucun test de runtime intermédiaire ne sont requis à cette étape.


## IDA names for native VehiclePaint evidence (29 December 2026)

The current PC IDB uses the stable names below; the [complete Chameleon IDA register](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/IDA_SYMBOL_RENAME_REGISTER_2026-12-29.md) maps all previous labels and contains the proof references.

- `sub_584EA0` (`0x00584EA0`) → `VehiclePaint_ValidateSelectionKey_584EA0`.
- `sub_58EDD0` (`0x0058EDD0`) → `VehiclePaint_LoadMaterialState_58EDD0`.
- `sub_585E30` (`0x00585E30`) → `VehiclePaint_UpdateMaterialState_585E30`.
- `sub_58B9A0` (`0x0058B9A0`) → `VehiclePaint_ResolveSelectedPaint_58B9A0`.

The historical label `sub_594560` is an interior code address in the containing function starting at `0x00593AC0`; it was deliberately left unrenamed and annotated in IDA.
