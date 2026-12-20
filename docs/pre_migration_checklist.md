# Checklist pré-migration — `0001_document_management`

**Date :** 2026-11-23
**Périmètre :** vérification et préparation uniquement. Aucune connexion d’écriture à Prisma, aucune migration exécutée, aucun rollback, aucun `prisma db push` / `migrate deploy`, aucune suppression de fichier.

Légende : **PASS** vérification réussie · **FAIL** problème bloquant · **WARNING** point à surveiller / action à prévoir · **NOT TESTED** non effectué volontairement.

## 1. Résultats

| # | Vérification | Statut | Détail |
|---|---|---|---|
| C-1 | Usage de `CREATE_TABLES_ON_STARTUP` | **PASS** | `app/core/config.py:122` : défaut `True`. `app/main.py` : **toutes** les opérations DDL du `lifespan` sont désormais regroupées dans un seul bloc `if settings.CREATE_TABLES_ON_STARTUP:` (`_ensure_user_auth_columns()`, `create_all()` et le complément `email_verified`). |
| C-2 | Variables d’environnement du projet | **PASS** | La clé est absente de `.env` et `.env.example` (noms seuls examinés), mais Compose injecte désormais `false` par défaut. Pour un démarrage **hors Compose**, définir explicitement `CREATE_TABLES_ON_STARTUP=false`. |
| C-3 | Transmission via Docker Compose | **PASS** | `compose.yaml:18` : `CREATE_TABLES_ON_STARTUP: "${CREATE_TABLES_ON_STARTUP:-false}"`. Vérifié avec `docker compose config` : `false` si la variable est absente, `false` si elle vaut `false`, `true` si elle vaut explicitement `true`. Aucun conteneur démarré. |
| C-4 | Méthode de désactivation | **PASS** | `CREATE_TABLES_ON_STARTUP=false` → aucun DDL au démarrage (`_ensure_user_auth_columns()`, `create_all()` et `ALTER … email_verified` non exécutés). Le contrôle de connexion `db_diagnostics()` reste actif (lecture seule). |
| C-5 | Démarrage avec le drapeau à `false` | **PASS** | Testé localement sur base SQLite temporaire : `/api/health` → `200 {"status":"ok"}`, aucune table créée (`create_all` non exécuté). Aucune cible Prisma utilisée. |
| C-6 | DDL résiduelle au démarrage | **PASS** | DDL identifié dans `_ensure_user_auth_columns()` : `ALTER TABLE users ADD COLUMN password_set`, `ADD COLUMN email_verified`, `ADD COLUMN google_sub` et `CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub` ; plus le bloc redondant `ALTER TABLE users ADD COLUMN email_verified` du `lifespan`. Tout ce bloc est maintenant conditionné par `CREATE_TABLES_ON_STARTUP` : en production (`false`), **aucune** de ces instructions ne s’exécute. Aucune colonne ni index existant n’a été supprimé ou modifié. |
| M-1 | Tables, ENUM et `schema_migrations` | **PASS** | 5 ENUM protégés par garde `pg_type` + schéma ; `document_versions`, `document_sync_jobs` en `IF NOT EXISTS` ; `schema_migrations` avec `INSERT … ON CONFLICT DO NOTHING`. |
| M-2 | Contraintes, FK, index, fonctions, triggers | **PASS** | CHECK nommés alignés sur les modèles, FK `CASCADE` / `SET NULL`, index partiels uniques, 9 fonctions `smartcampus_*`, 6 triggers recréés via `DROP TRIGGER IF EXISTS` + `CREATE TRIGGER`. |
| M-3 | Compatibilité PostgreSQL 17 / pgvector | **PASS** | UP appliqué réellement (`ON_ERROR_STOP=1`, RC 0) sur un conteneur isolé `pgvector/pgvector:pg17` avec `vector(768)`, HNSW et GIN préexistants. Le SQL n’utilise aucune fonctionnalité spécifique à une version mineure. |
| M-4 | Préservation des 58 chunks | **PASS** | Après UP sur la base isolée : 58 lignes, empreinte MD5 de toutes les colonnes (embeddings inclus) identique à l’avant-migration. |
| M-5 | Préservation `vector(768)` / HNSW / GIN | **PASS** | Type `vector(768)` inchangé ; définitions de `rag_chunks_embedding_idx` (`hnsw … vector_cosine_ops`) et `rag_chunks_metadata_idx` (`gin`) identiques avant/après. 3 index **additifs** créés (`ix_rag_chunks_*`). Aucun `DROP INDEX`, `REINDEX` ou `ALTER … embedding`. |
| M-6 | Absence d’opérations destructives | **PASS** | Aucun `DROP TABLE/COLUMN/TYPE`, `TRUNCATE`, `DELETE` ni `ALTER … embedding`. Seuls des `DROP TRIGGER IF EXISTS` portant sur les triggers créés par le script. `UPDATE` présents uniquement à l’intérieur des fonctions (exécutées plus tard), jamais au moment du UP. `ALTER COLUMN date_ajout TYPE TIMESTAMPTZ` est conditionné à `documents` vide (contrôlé : 0 ligne sur Prisma). |
| B-1 | Fichier de sauvegarde | **PASS** | `backups/smartcampus_prisma_backup_2026-11-23.dump` existe, 272 627 octets. |
| B-2 | Intégrité SHA-256 | **PASS** | `b43c3de02441284de3efa5f6d0a30fe921958cf95b7d30341bf5554d855e5a42` — correspondance exacte. |
| B-3 | Ignore Git | **PASS** | `backups/` présent dans `.gitignore` (ligne 41). |
| P-1 | Procédure d’application | **PASS** | Décrite en section 2 ci-dessous. |
| N-1 | Application réelle sur Prisma | **NOT TESTED** | Volontairement exclue de cette tâche. |
| N-2 | Rollback / DOWN | **NOT TESTED** | Volontairement exclu ; le DOWN reste destructif et nécessite une décision explicite. |

Aucun **FAIL**.

## 1.1 Tests de configuration exécutés

| Test | Méthode | Résultat |
|---|---|---|
| Interpolation Compose, variable absente | `docker compose config --format json` (seule la valeur `CREATE_TABLES_ON_STARTUP` a été lue dans la sortie JSON) | **PASS** → `false` |
| Interpolation Compose, variable explicitement `false` | idem avec `CREATE_TABLES_ON_STARTUP=false` | **PASS** → `false` |
| Interpolation Compose, variable explicitement `true` | idem avec `CREATE_TABLES_ON_STARTUP=true` (scénario de développement) | **PASS** → `true` |
| Démarrage local, drapeau `false` | Base SQLite temporaire contenant une table `users(id)` incomplète + `TestClient` | **PASS** → `/api/health` = 200 ; colonnes et index inchangés ; aucune autre table créée |
| Démarrage local, drapeau `true` (développement) | même scénario avec `CREATE_TABLES_ON_STARTUP=true` | **PASS** → DDL applicatif toujours disponible en dev |
| Suite de tests | `python -m pytest -q` | **PASS** → 53 passed, 1 warning Starlette préexistant |

Seul `docker compose config` a été utilisé côté Docker : **aucun conteneur applicatif connecté à Prisma n’a été démarré**, et aucune valeur sensible n’a été affichée.

## 2. Procédure d’application (à exécuter plus tard, par un opérateur autorisé)

### 2.1 Vérifications préalables

1. Confirmer que la sauvegarde du 2026-11-23 est toujours présente et que son SHA-256 correspond (B-1/B-2).
2. Contrôles SQL **lecture seule** sur Prisma, avec le même utilisateur que la migration :
   ```sql
   SELECT current_schema();                                  -- doit être public
   SELECT version();                                         -- 17.x
   SELECT COUNT(*) FROM rag_chunks;                          -- 58
   SELECT COUNT(*) FROM documents;                           -- 0
   SELECT indexname FROM pg_indexes
    WHERE tablename='rag_chunks' ORDER BY indexname;         -- HNSW + GIN + pkey
   SELECT to_regclass('public.schema_migrations');           -- NULL si table absente
   ```
   - Si `to_regclass('public.schema_migrations')` retourne `NULL` : la table de suivi n’existe pas, donc la migration `0001` n’est **pas enregistrée** ; poursuivre.
   - Si la table existe : vérifier `SELECT COUNT(*) FROM schema_migrations WHERE version='0001';` → doit retourner `0`. Si elle retourne `1` ou plus, la migration est déjà appliquée : **ne pas relancer**.
3. Arrêter le backend et tout worker avant d’appliquer le UP : aucune écriture concurrente.
4. Ne pas lancer `prisma db push`, `prisma migrate deploy`, ni le DOWN.

### 2.2 Configuration de production

- Action **A-2 — appliquée** : `compose.yaml:18` utilise désormais
  `CREATE_TABLES_ON_STARTUP: "${CREATE_TABLES_ON_STARTUP:-false}"`. Sans variable définie, Compose injecte `false` ; il est également possible de forcer `false` explicitement. Pour un déploiement **hors Compose**, conserver `CREATE_TABLES_ON_STARTUP=false` dans l’environnement.
- `docker compose run -e CREATE_TABLES_ON_STARTUP=false …` reste utile pour un conteneur ponctuel, mais le défaut Compose est maintenant sûr.
- En développement, poser `CREATE_TABLES_ON_STARTUP=true` si l’auto-création des tables est souhaitée ; en production, laisser `false` : le schéma est piloté uniquement par les migrations.
- Utiliser `DATABASE_URL_DIRECT` (URL non poolée) pour le DDL. `APP_ENV=production` recommandé.
- Ne redémarrer le backend qu’**après** le UP et ses contrôles post-migration.

### 2.3 Exécution du fichier SQL

- Client : `psql` **17** (le `pg_dump`/`psql` 12.4 local est incompatible avec le serveur 17.2). L’image `postgres:17-alpine` peut être utilisée avec un montage read-only de `migrations/`.
- La connexion doit être fournie par un script qui lit `DATABASE_URL_DIRECT` et la transmet via variables d’environnement `PGHOST/PGPORT/PGUSER/PGDATABASE/PGPASSWORD/PGSSLMODE` : **jamais la chaîne en ligne de commande, jamais affichée dans un log**.
- Commande logique (valeurs d’environnement injectées par le script) :
  ```bash
  psql -v ON_ERROR_STOP=1 -f /migrations/0001_document_management_up.sql
  ```
- Le script contient `BEGIN; … COMMIT;` : toute erreur annule **tout** le travail.

### 2.4 Éviter une double exécution

- Désigner un seul opérateur et une seule session d’exécution ; vérifier le verrou applicatif (backend/workers arrêtés).
- Avant exécution : appliquer la règle de la section 2.1 — `to_regclass('public.schema_migrations')` doit être `NULL`, ou, si la table existe, `SELECT COUNT(*) FROM schema_migrations WHERE version='0001';` doit retourner `0`.
- Le UP est idempotent (`IF NOT EXISTS`, `CREATE OR REPLACE FUNCTION`, `INSERT … ON CONFLICT DO NOTHING`) : un rejeu accidentel ne duplique pas les objets, mais il doit quand même être évité et contrôlé.
- Après exécution : la ligne `0001` doit exactement apparaître une fois.

### 2.5 Vérifications post-migration

```sql
SELECT to_regclass('public.schema_migrations');                              -- public.schema_migrations
SELECT COUNT(*) FROM schema_migrations WHERE version='0001';                  -- exactement 1
SELECT version, name, applied_at FROM schema_migrations WHERE version='0001';  -- 1 ligne
SELECT COUNT(*) FROM rag_chunks;                          -- 58
SELECT format_type(a.atttypid, a.atttypmod)
  FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
 WHERE c.relname='rag_chunks' AND a.attname='embedding';  -- vector(768)
SELECT indexname, indexdef FROM pg_indexes
 WHERE tablename='rag_chunks' ORDER BY indexname;         -- HNSW + GIN toujours présents
SELECT COUNT(*) FROM document_versions;                   -- 0
SELECT COUNT(*) FROM document_sync_jobs;                  -- 0
SELECT typname FROM pg_type
 WHERE typname IN ('document_statut','document_version_statut','sync_operation',
                   'sync_statut','rag_chunk_statut');     -- 5 lignes
SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname='public' AND p.proname LIKE 'smartcampus_%';  -- 9 fonctions
SELECT data_type FROM information_schema.columns
 WHERE table_name='documents' AND column_name='date_ajout';    -- timestamp with time zone
```
Comparer également l’empreinte des 58 chunks avec celle relevée avant migration. Puis seulement alors redémarrer le backend avec `CREATE_TABLES_ON_STARTUP=false` et contrôler `/api/health`.

### 2.6 En cas d’erreur

1. Ne pas relancer aveuglément : avec `ON_ERROR_STOP=1` et la transaction unique, un échec doit laisser la base dans son état initial.
2. Vérifier immédiatement `SELECT to_regclass('public.schema_migrations');` puis `SELECT COUNT(*) FROM schema_migrations WHERE version='0001';` (doit rester `0` après un rollback automatique de transaction) et `SELECT COUNT(*) FROM rag_chunks;` ; conserver le message d’erreur complet (sans identifiants).
3. Maintenir le backend et les workers arrêtés ; ne pas tenter de contournement via Prisma Migrate.
4. Ne pas exécuter le DOWN : il est destructif et soumis à un garde-fou explicite. Toute décision de rollback doit être validée séparément avec la sauvegarde vérifiée.
5. En cas de doute, revenir à la sauvegarde dans un environnement isolé pour reproduire, puis reprendre la procédure depuis 2.1.

## 3. Conclusion

**GO** — la migration UP est prête à être appliquée sur Prisma : sauvegarde vérifiée, migration validée réellement sur PostgreSQL 17 + pgvector isolé, 58 chunks et index HNSW/GIN préservés, aucun **FAIL**.

Actions / contrôles avant redémarrage du backend : confirmer que `CREATE_TABLES_ON_STARTUP=false` est bien la valeur effective (défaut Compose désormais sûr, action A-2 appliquée) et exécuter les contrôles post-migration de la section 2.5, y compris la présence **exactement unique** de la version `0001` dans `schema_migrations` et l’utilisation de `to_regclass()` en pré-migration. L’application effective sur Prisma reste **NOT TESTED** par construction et doit être réalisée par l’opérateur autorisé selon la procédure ci-dessus.
