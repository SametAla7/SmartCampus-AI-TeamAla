# Gestion des documents & synchronisation avec la base vectorielle — conception

> Analyse de `app/models/`, `app/api/`, `app/services/`, `app/core/config.py`, `app/db/` et inspection **en lecture seule** de la base Prisma (tables, colonnes, index, volumes).
> **Aucun code, configuration ou donnée n’a été modifié** ; seul ce document a été créé. Légende : ✅ existant dans le code, ⚠️ existant physiquement en base mais non piloté par l’application, 🆕 proposition.

## 1. Éléments déjà implémentés

| Élément | État réel |
|---|---|
| ✅ Table `documents` (`app/models/document.py`) | `id UUID PK`, `candidature_id UUID FK → candidatures.id ON DELETE CASCADE`, `nom VARCHAR(255)`, `type VARCHAR(100)`, `taille_octets INTEGER NULL`, `storage_key VARCHAR(500)`, `date_ajout TIMESTAMPTZ`. Relation `Candidature.documents` en `cascade="all, delete-orphan"`. |
| ✅ API documents | `POST /api/candidatures/{id}/documents` (upload multipart `file`), `GET /api/candidatures/{id}/documents` (liste), `GET /api/documents/{id}/download` (`FileResponse`). Contrôle d’accès via `can_access_candidature()` (admin, candidat propriétaire, responsable académique assigné, responsable entretien lié). |
| ✅ Service `document_service.py` | Écrit le binaire dans `DOCUMENT_STORAGE_PATH` avec une clé `uuid4`, valide taille (≤ `DOCUMENT_MAX_SIZE_MB`, défaut 10), fichier non vide et extension dans `DOCUMENT_ALLOWED_EXTENSIONS`. **Aucune mise à jour ni suppression de document n’est exposée.** |
| ✅ Config (`app/core/config.py`) | `DOCUMENT_STORAGE_PATH`, `DOCUMENT_MAX_SIZE_MB`, `DOCUMENT_ALLOWED_EXTENSIONS` (pdf, png, jpg, jpeg, doc, docx, txt, csv) ; `RAG_CORPUS_DIR`, `RAG_VECTOR_STORE`, `RAG_EMBEDDING_PROVIDER`, `CHATBOT_*`. |
| ✅ Administration RAG | `GET /api/admin/rag/status`, `POST /api/admin/rag/reindex` (réservé `ADMINISTRATEUR`) ; `rag_service.py` renvoie `503 RAG_NOT_CONFIGURED` / `RAG_EMBEDDING_NOT_IMPLEMENTED` : **aucun embedding n’est réellement produit**. |
| ✅ Chatbot | `chatbot_service.generate_reply()` renvoie une chaîne factice (`"reponse du chatbot"`) si configuré ; pas de recherche vectorielle. |
| ⚠️ Table `rag_chunks` (Prisma) | Présente physiquement : `chunk_id TEXT PK`, `source_file TEXT`, `institution TEXT`, `entity_id TEXT`, `chunk_type TEXT`, `content TEXT`, `metadata JSONB`, `embedding vector (pgvector)`, `created_at TIMESTAMP`. Index `hnsw` (cosinus) sur `embedding`, index `gin` sur `metadata`. **58 lignes, 2 fichiers source, types `formation`/`semester`/`modules`/…**. Aucun modèle SQLAlchemy ni code Python ne la référence : corpus externe au backend FastAPI. |

**Constat** : le stockage fichier et une table vectorielle existent déjà ; il ne faut **ni recréer `documents`, ni recréer `rag_chunks`**. Il manque le versionnage, les empreintes, le suivi des traitements et le lien entre un fichier uploadé et ses chunks.

## 2. Modèle relationnel proposé

### 2.1 `documents` (✅ existante — colonnes ajoutées, sans renommage)

| Colonne | Type | Contrainte | Statut |
|---|---|---|---|
| `id` | `UUID` | PK, défaut `uuid4` | existant |
| `candidature_id` | `UUID` | FK → `candidatures.id`, `ON DELETE CASCADE`, `NOT NULL`, index | existant |
| `nom`, `type`, `taille_octets`, `storage_key`, `date_ajout` | `VARCHAR(255)`, `VARCHAR(100)`, `INTEGER`, `VARCHAR(500)`, `TIMESTAMPTZ` | conservées telles quelles | existant |
| `statut` 🆕 | `ENUM('ACTIF','ARCHIVE','SUPPRIME')` | `NOT NULL`, défaut `ACTIF` (suppression logique) | proposé |
| `version_courante` 🆕 | `INTEGER` | `NOT NULL`, défaut `1`, `CHECK (> 0)` | proposé |
| `hash_sha256` 🆕 | `CHAR(64)` | `NULL` (compatibilité avec les lignes existantes) | proposé |
| `date_modification` 🆕 | `TIMESTAMPTZ` | `NULL` | proposé |
| `ajoute_par_id` 🆕 | `UUID` | FK → `users.id`, `ON DELETE SET NULL`, `NULL` | proposé |

Index proposé : `(candidature_id, statut)`. Aucune contrainte `UNIQUE(candidature_id, nom)` n’est ajoutée d’office (risque de doublons historiques) ; à envisager après nettoyage.

### 2.2 `document_versions` (🆕 nouvelle table — une ligne par version immutable)

| Colonne | Type | Contrainte |
|---|---|---|
| `id` | `UUID` | PK, défaut `uuid4` |
| `document_id` | `UUID` | FK → `documents.id`, `ON DELETE CASCADE`, `NOT NULL`, index |
| `numero` | `INTEGER` | `NOT NULL`, `CHECK (> 0)`, `UNIQUE(document_id, numero)` |
| `storage_key` | `VARCHAR(500)` | `NOT NULL`, `UNIQUE` (clef physique dans `DOCUMENT_STORAGE_PATH`) |
| `nom_original`, `type_mime` | `VARCHAR(255)`, `VARCHAR(100)` | `NOT NULL` |
| `taille_octets` | `INTEGER` | `NOT NULL`, `CHECK (> 0)` |
| `hash_sha256` | `CHAR(64)` | `NOT NULL` (détection ajout / modification / suppression) |
| `statut` | `ENUM('DISPONIBLE','ARCHIVE','SUPPRIME')` | `NOT NULL`, défaut `DISPONIBLE` |
| `cree_par_id` | `UUID` | FK → `users.id`, `ON DELETE SET NULL`, `NULL` |
| `date_creation` | `TIMESTAMPTZ` | `NOT NULL`, défaut `now()` |

### 2.3 `document_sync_jobs` (🆕 nouvelle table — traçabilité des traitements)

| Colonne | Type | Contrainte |
|---|---|---|
| `id` | `UUID` | PK, défaut `uuid4` |
| `document_version_id` | `UUID` | FK → `document_versions.id`, `ON DELETE CASCADE`, `NOT NULL`, index |
| `operation` | `ENUM('ADD','UPDATE','DELETE')` | `NOT NULL` |
| `statut` | `ENUM('PENDING','RUNNING','SUCCESS','FAILED','CANCELLED')` | `NOT NULL`, défaut `PENDING` |
| `tentatives`, `max_tentatives` | `INTEGER` | défaut `0` / `3`, `CHECK (>= 0)` |
| `derniere_erreur` | `TEXT` | `NULL` (code d’erreur uniquement, sans secret) |
| `demande_par_id` | `UUID` | FK → `users.id`, `ON DELETE SET NULL`, `NULL` |
| `date_creation`, `date_debut`, `date_fin` | `TIMESTAMPTZ` | `date_creation NOT NULL` défaut `now()` ; les autres `NULL` |

Contrainte proposée : index partiel unique `UNIQUE(document_version_id) WHERE statut IN ('PENDING','RUNNING')` (un seul traitement actif par version) ; index `(statut, date_creation)` pour la file d’attente.

### 2.4 `rag_chunks` (⚠️ existante — à réutiliser, pas à recréer)

Conserver toutes les colonnes et les index `hnsw`/`gin` existants. Ajouter uniquement, de façon **nullable** :

| Colonne ajoutée | Type | Contrainte | Rôle |
|---|---|---|---|
| `document_version_id` 🆕 | `UUID` | FK → `document_versions.id`, `ON DELETE SET NULL`, `NULL` | relie un chunk à la version exacte d’un fichier uploadé |
| `sync_job_id` 🆕 | `UUID` | FK → `document_sync_jobs.id`, `ON DELETE SET NULL`, `NULL` | relie un chunk au traitement qui l’a produit |
| `statut` 🆕 | `ENUM('ACTIVE','STALE','DELETED')` | défaut `ACTIVE` | marque les chunks obsolètes sans suppression physique |
| `updated_at` 🆕 | `TIMESTAMPTZ` | défaut `now()` | suivi de modification |

Les 58 lignes actuelles restent valides (nouvelles colonnes `NULL`, `statut=ACTIVE`) : elles correspondent au corpus externe (`source_file`, `institution`, `entity_id`). Le champ `entity_id` existant n’est pas détourné : un lien explicite `document_version_id` est plus sûr.

## 3. Diagramme ERD (Mermaid)

```mermaid
erDiagram
    CANDIDATURES ||--o{ DOCUMENTS : " possède (existant)"
    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : " versionne (nouveau)"
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_SYNC_JOBS : " traitements (nouveau)"
    DOCUMENT_VERSIONS ||--o{ RAG_CHUNKS : " chunks liés (nullable)"
    DOCUMENT_SYNC_JOBS ||--o{ RAG_CHUNKS : " produits par (nullable)"
    USERS ||--o{ DOCUMENTS : " ajoute_par_id"
    USERS ||--o{ DOCUMENT_VERSIONS : " cree_par_id"
    USERS ||--o{ DOCUMENT_SYNC_JOBS : " demande_par_id"

    DOCUMENTS {
        uuid id PK
        uuid candidature_id FK
        varchar nom
        varchar type
        integer taille_octets
        varchar storage_key
        timestamptz date_ajout
        enum statut "ACTIF|ARCHIVE|SUPPRIME (nouveau)"
        integer version_courante "nouveau"
        char hash_sha256 "nouveau"
    }
    DOCUMENT_VERSIONS {
        uuid id PK
        uuid document_id FK
        integer numero
        varchar storage_key UK
        varchar nom_original
        varchar type_mime
        integer taille_octets
        char hash_sha256
        enum statut "DISPONIBLE|ARCHIVE|SUPPRIME"
        timestamptz date_creation
    }
    DOCUMENT_SYNC_JOBS {
        uuid id PK
        uuid document_version_id FK
        enum operation "ADD|UPDATE|DELETE"
        enum statut "PENDING|RUNNING|SUCCESS|FAILED|CANCELLED"
        integer tentatives
        text derniere_erreur
        timestamptz date_creation
    }
    RAG_CHUNKS {
        text chunk_id PK
        text source_file
        text institution
        text entity_id
        text chunk_type
        text content
        jsonb metadata
        vector embedding "HNSW cosinus existant"
        timestamptz created_at
        uuid document_version_id FK "nouveau"
        uuid sync_job_id FK "nouveau"
        enum statut "ACTIVE|STALE|DELETED (nouveau)"
    }
```

`DOCUMENTS`, `CANDIDATURES`, `USERS` et `RAG_CHUNKS` existent ; `DOCUMENT_VERSIONS` et `DOCUMENT_SYNC_JOBS` sont nouveaux ; les champs annotés « nouveau » sont des ajouts additifs.

## 4. Exemple concret

1. **Ajout** : un candidat upload `CV.pdf` via `POST /api/candidatures/{id}/documents`. Le service écrit le binaire sous une clé UUID, crée `documents` (`statut=ACTIF`, `version_courante=1`) et `document_versions` n°1 avec `hash_sha256`. Un `document_sync_jobs` `ADD/PENDING` est inséré ; le worker calcule les embeddings, remplit `rag_chunks` avec `document_version_id` et `sync_job_id`, puis passe le job en `SUCCESS`.
2. **Modification** : le candidat dépose une nouvelle version. Une `document_versions` n°2 est créée (nouveau `storage_key`, hash différent) ; `documents.version_courante=2`. Le job `UPDATE` marque les chunks de la version 1 en `STALE` et insère ceux de la version 2 en `ACTIVE` — aucun chunk n’est supprimé aveuglément.
3. **Suppression** : l’administrateur demande la suppression. `documents.statut=SUPPRIME` et les versions passent en `SUPPRIME` (suppression logique) ; un job `DELETE` marque les chunks correspondants en `DELETED`. Le fichier binaire n’est effacé que par une politique de rétention explicite, jamais par le flux de synchronisation.

### 4.1 Règles de suppression logique (migration 0001, correction P1)

Les règles sont portées par les helpers PostgreSQL `smartcampus_soft_delete_document()`
et `smartcampus_soft_delete_version()`, appelés aussi bien par les triggers de changement
de statut que par le trigger des jobs de synchronisation :

| Déclencheur | Document | Versions | Chunks |
|---|---|---|---|
| `documents.statut → SUPPRIME` | déjà `SUPPRIME` | **toutes** → `SUPPRIME` | tous ceux liés aux versions → `DELETED` |
| Job `DELETE` ciblant le **document** → `SUCCESS` | → `SUPPRIME` | **toutes** → `SUPPRIME` | tous → `DELETED` |
| Job `DELETE` ciblant une **version** → `SUCCESS` | inchangé | **version ciblée uniquement** → `SUPPRIME` | ceux de cette version → `DELETED` |
| `document_versions.statut → SUPPRIME` | inchangé | la version ciblée | ceux de cette version → `DELETED` |
| Suppression **physique** (document ou version) | ligne supprimée | cascade ou `SET NULL` sur les jobs | `DELETED` + `document_version_id=NULL` |

Garanties d’idempotence et de non-récursivité :

- les helpers ne modifient que `rag_chunks` et `document_versions` (aucune écriture sur
  `documents` ou `document_sync_jobs`) : aucun cycle de triggers ;
- chaque `UPDATE` est protégé par `WHERE statut <> …`, et les triggers `AFTER UPDATE OF statut`
  vérifient `OLD.statut IS DISTINCT FROM NEW.statut` : rejouer une suppression n’écrit aucune
  ligne (vérifié via `xmin` dans le harness PostgreSQL réel) ;
- les hooks ne touchent jamais les 58 chunks historiques (`document_version_id IS NULL`) ;
- le `CHECK ck_sync_job_target` autorise les deux cibles à devenir `NULL` après suppression
  physique, ce qui préserve l’historique des jobs.

Le comportement réel est validé par `python tests/postgres/real_0001_triggers.py` sur une
base PostgreSQL locale isolée (jamais sur Prisma).

## 5. Notes d’intégration (aucune modification appliquée)

- Respecter les conventions actuelles : `UUID` + `Uuid` SQLAlchemy, `TIMESTAMPTZ`, `Enum` Python mappé par `SAEnum`, `Base` déclarative, sessions `get_db`, services dans `app/services/`, routes dans `app/api/`, schémas Pydantic dans `app/schemas/`.
- Aucun Alembic n’est configuré dans le dépôt : toute évolution de schéma devra être **additive** et appliquée avec une migration contrôlée (jamais de `DROP`/`TRUNCATE`).
- Réutiliser `can_access_candidature()` pour l’accès aux versions ; réserver `rag_chunks` aux traitements d’administration/RAG.
- Le backend ne génère pas encore d’embeddings : la file `document_sync_jobs` et le worker restent à implémenter ; `rag_service.reindex()` retourne aujourd’hui `503`.
