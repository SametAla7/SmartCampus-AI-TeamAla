# Migrations — gestion des documents (0001)

## Sources de vérité

- `0001_document_management_up.sql` et `0001_document_management_down.sql` sont les
  scripts de référence pour les objets `document_versions`, `document_sync_jobs` et
  les colonnes ajoutées à `documents` / `rag_chunks`.
- Les modèles SQLAlchemy (`app/models/document*.py`, `app/models/rag_chunk.py`) doivent
  rester **strictement alignés** sur ces scripts (noms de contraintes, d’index, types,
  defaults). Tout écart sera détecté par le test d’alignement
  `tests/test_document_management.py::test_models_match_migration_ddl`.
- Aucune migration n’a été exécutée sur Prisma lors de leur correction.

## Suivi des migrations (stratégie compatible Prisma)

La table `schema_migrations` est créée par le UP et conservée par le DOWN :

```sql
SELECT version, name, applied_at, notes FROM schema_migrations ORDER BY version;
```

Le projet n’embarque pas de `prisma/schema.prisma` : Prisma est uniquement l’hébergeur
PostgreSQL, et le schéma applicatif est piloté par SQLAlchemy. Tant qu’il n’y a pas de
Prisma Migrate dans le dépôt, il n’y a donc pas de conflit de propriété du schéma.

Si Prisma Migrate est introduit ultérieurement, appliquer l’une des deux options :

1. **Baseline explicite** — copier le UP dans `prisma/migrations/0001_document_management/migration.sql`,
   puis marquer l’état comme déjà appliqué :
   `prisma migrate resolve --applied 0001_document_management`.
2. **Diff contrôlé** — générer le SQL de famille avec
   `prisma migrate diff --from-url "$DATABASE_URL_DIRECT" --to-schema-datamodel prisma/schema.prisma --script`
   et vérifier que le diff ne propose **ni** `DROP TABLE` sur `rag_chunks`, **ni** `DROP INDEX`
   sur `rag_chunks_embedding_idx` / `rag_chunks_metadata_idx`, **ni** `DROP TYPE vector`.

Règles associées :

- Ne jamais lancer `prisma db push` sur cette base sans revue manuelle du diff.
- En production, positionner `CREATE_TABLES_ON_STARTUP=false` : `Base.metadata.create_all()`
  ne connaît ni les triggers ni la table `schema_migrations` et ne doit pas piloter le schéma.
- Le nom de la version (`0001`) est la clé commune entre ce dépôt et `schema_migrations`.

### Numérotation 0003/0004 — structure académique et finances

La base Prisma distante utilise déjà la version `0002` pour `document_catalog_pipeline`.
Les migrations préparées dans ce dépôt ont donc été renommées pour éviter toute collision :

| Version | Nom | Fichiers |
| --- | --- | --- |
| `0003` | `academic_structure` | `0003_academic_structure_up.sql`, `0003_academic_structure_down.sql` |
| `0004` | `financial_publication` | `0004_financial_publication_up.sql`, `0004_financial_publication_down.sql` |

Ordre d'application : `0003` puis `0004`. Ordre de rollback strict : `0004` puis `0003`.

Les entrées `0001` et `0002` déjà présentes sur Prisma ne doivent jamais être modifiées
ni supprimées. Le `DOWN` de `0003` ne supprime que la trace `0003`, et le `DOWN` de
`0004` ne supprime que la trace `0004`.

## Suppression logique (correction P1)

Un document qui passe en `SUPPRIME` entraîne désormais **toutes** ses versions en
`SUPPRIME` et tous les chunks liés en `DELETED`. Un job `DELETE` passé en `SUCCESS`
produit le même résultat : ciblant le document, il supprime logiquement le document,
ses versions et ses chunks ; ciblant une version, il ne touche que cette version et
ses chunks. La logique est factorisée dans `smartcampus_soft_delete_document(uuid)` et
`smartcampus_soft_delete_version(uuid)`, avec des gardes `statut <> …` et
`OLD.statut IS DISTINCT FROM NEW.statut` : aucun cycle de triggers, aucune écriture
redondante lors d’un rejeu.

Le comportement est couvert par deux niveaux de tests :

- `tests/test_document_management.py::test_soft_delete_p1_sql_contract` vérifie le
  contrat SQL (statique, sans exécuter la migration) ;
- `python tests/postgres/real_0001_triggers.py` applique le UP sur une base PostgreSQL
  **locale isolée** puis exécute les scénarios réels, y compris le contrôle
  d’idempotence via `xmin`. Ce script ne se connecte jamais à Prisma et supprime la
  base temporaire en fin d’exécution.

## Application (procédure, non exécutée ici)

1. Sauvegarde `pg_dump` et vérification de sa lisibilité.
2. Contrôle préalable en lecture seule :
   `SELECT COUNT(*) FROM rag_chunks;` → **58**,
   `SELECT indexname FROM pg_indexes WHERE tablename='rag_chunks';` → présence de
   `rag_chunks_embedding_idx` et `rag_chunks_metadata_idx`.
3. Arrêt des écritures applicatives, puis application du UP avec le même utilisateur
   que celui de la configuration (`DATABASE_URL_DIRECT`).
4. Contrôles post-application : compte de `rag_chunks` toujours à 58, index HNSW/GIN
   présents, ligne `0001` dans `schema_migrations`.

## Rollback

Le DOWN est **destructif et non réversible** : il supprime les versions, l’historique
des jobs et les colonnes ajoutées. Il exige un paramètre explicite :

```sql
SET smartcampus.allow_destructive_rollback = '1';
-- puis exécuter 0001_document_management_down.sql
```

Sans ce paramètre, le script s’arrête avant toute modification. Le rollback du code
applicatif doit être effectué dans le même déploiement.
