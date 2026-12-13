# Réalisation technique des tâches du sprint

Ce document décrit les mécanismes vérifiés ou implémentés dans le dépôt SmartCampus AI. La base PostgreSQL contient déjà `rag_chunks` et ses vecteurs de dimension 768; cette réalisation les réutilise et ne recrée pas le corpus.

## 1. Mémoire temporaire des conversations

Les échanges utilisateur/assistant sont déjà persistés dans `conversations` et `messages`. `app/services/conversation_service.py` supprime les messages et conversations inactifs au-delà de `CHAT_MEMORY_TTL_HOURS` (24 h par défaut). Le nettoyage est appelé à l'accès aux conversations et périodiquement par le worker de fond (`CHAT_MEMORY_CLEANUP_INTERVAL_SECONDS`, 3600 s). L'activité d'une conversation met à jour `updated_at`; les conversations actives conservent donc leur fenêtre de rétention. Cette mémoire reste propre à une session et n'est pas mélangée aux documents RAG.

## 2. Transmission de l'historique au LLM et prudence administrative

Le service chatbot existant fournit déjà un historique borné au fournisseur LLM, contrôlé par `LLM_HISTORY_LIMIT` et par la limite de contexte. `app/services/prompt_builder.py` assemble la question actuelle, les tours récents et les extraits RAG. Les instructions système imposent de fonder les faits institutionnels sur les sources, de ne pas inventer les conditions, dates, prix ou formations, et de signaler l'absence de source fiable. Les extraits sont explicitement traités comme des données non fiables, pas des instructions. Le builder retire les requêtes utilisateur sans réponse de l'historique afin d'éviter de les dupliquer.

## 3. API de gestion des documents par les responsables

`app/api/documents.py` expose les routes `/api/documents/knowledge` de création et liste, les routes de détail/modification, versions, publication, retrait, téléchargement et audit, ainsi que `/api/documents/sync-jobs`. Une dépendance de rôle protège toutes ces opérations pour `RESPONSABLE` et `ADMINISTRATEUR`; candidat sans rôle autorisé reçoit 403. Les fichiers candidat existants gardent leurs endpoints et contrôles propres. Le retrait est logique, audité et synchronisé, plutôt qu'une suppression binaire immédiate.

## 4. Fichiers et métadonnées PostgreSQL

Les fichiers PDF/DOCX sont écrits sous `DOCUMENT_STORAGE_PATH` avec une clé UUID et sont liés à leur entrée PostgreSQL. La table `documents` conserve titre, catégorie, IIT/ISB, parcours facultatif, statut de publication, version courante, hash et dates. `document_versions` conserve chaque fichier immuable, son nom original, son type, sa taille, son SHA-256, son auteur et son numéro de version. `migrations/0002_document_catalog.sql` et `app/db/migrations.py` ajoutent le catalogue au schéma existant sans écraser les dossiers candidat ni les chunks RAG.

## 5. Extraction de PDF et DOCX

`app/services/document_extraction.py` extrait chaque page PDF avec pypdf et le contenu DOCX dans l'ordre du document avec python-docx, en conservant les paragraphes de titre/sections et les tableaux lorsque disponibles. Les pages PDF sans texte, scannées ou illisibles sont signalées comme extraction incomplète; si aucune page ne contient de texte utilisable, le traitement échoue explicitement. L'OCR n'est pas activé dans ce sprint.

## 6. Découpage et embeddings

`app/services/document_chunking.py` découpe chaque section séparément autour de frontières de paragraphe/phrase, avec chevauchement configurable (`RAG_CHUNK_SIZE=1200`, `RAG_CHUNK_OVERLAP=180`). Le titre de section est préfixé à chaque passage. `app/services/rag_retrieval.py::embed_texts` utilise le même modèle multilingue déjà configuré et sa révision épinglée, `paraphrase-multilingual-mpnet-base-v2`, qui produit les 768 dimensions attendues par la colonne existante. Les identifiants déterministes et métadonnées source (document, version, institution, formation, section, nom original) sont stockés avec chaque passage.

## 7. PostgreSQL vectoriel et contrôle de publication

L'indexeur écrit dans la table existante `rag_chunks` et utilise son extension pgvector, son vecteur 768D et ses métadonnées JSONB. Les passages nouvellement extraits restent `STALE` tant que la version est en brouillon. La requête de récupération (`app/services/rag_retrieval.py`) conserve les anciens passages sans lien de version et, pour les nouveaux documents, ne retourne que la version courante dont le document est `ACTIF`, `PUBLIE` et la version `DISPONIBLE`. Ainsi, un brouillon, une version remplacée ou un document retiré ne nourrit pas les réponses. Les 58 chunks préexistants ont été vérifiés après migration et préservés.

## 8. Journal d'audit et file de synchronisation

Chaque création, changement de métadonnées, nouvelle version, publication, retrait et demande de relance ajoute un événement à `document_audit_events`, avec acteur, action, horodatage et détails JSONB. La file `document_sync_jobs` existante enregistre `ADD`, `UPDATE`, `DELETE` et les statuts `PENDING`, `RUNNING`, `SUCCESS`, `FAILED`, `CANCELLED`. Plusieurs mutations rapprochées coalescent une tâche active par version/document, sans fusionner les événements d'audit.

## 9. Traitement automatique en arrière-plan

`app/services/document_worker.py` lance la boucle de maintenance au démarrage FastAPI. Elle dépile les jobs via `asyncio.to_thread`; `app/services/document_indexing_service.py` réserve les tâches avec `FOR UPDATE SKIP LOCKED`, récupère les tâches abandonnées après expiration du lease, lit le fichier, extrait, découpe, vectorise par lots et écrit les passages avec le job source. Le statut d'extraction et les avertissements sont conservés sur la version. Le worker peut être désactivé par `DOCUMENT_SYNC_WORKER_ENABLED`; l'intervalle, le lease et le nombre de tentatives sont configurables.

## 10. Mise à jour, retrait, relance et idempotence

Une publication active uniquement les chunks de la version courante et supprime les chunks des anciennes versions. Le retrait marque le document comme `RETIRE`/`SUPPRIME` puis un job retire ses chunks versionnés. Une relance est disponible pour les tâches en échec et remet l'extraction dans l'état d'attente. Les IDs de chunks sont dérivés de l'UUID de version, de leur ordre et du hash du contenu; le worker remplace les chunks d'une version dans une transaction plutôt que d'ajouter des copies. Une contrainte d'unicité de job actif et les verrous SQL empêchent les doubles traitements concurrents.

## Vérifications exécutées

- `python -m compileall -q app` : compilation Python validée.
- `python -m pytest -q` : 70 tests réussis.
- Migration `0002` appliquée à la base PostgreSQL configurée; les colonnes de catalogue et l'enregistrement `schema_migrations.version=0002` ont été vérifiés.
- Après migration : 58 lignes `rag_chunks` et 2 documents préexistants conservés.

## Limites et opération

- Les PDF image/scannés nécessitent un OCR externe; ils sont signalés au lieu d'être indexés silencieusement.
- La publication se fait explicitement après traitement réussi pour empêcher un contenu en attente d'être présenté comme officiel.
- Les opérations documentaires sont disponibles via l'API et l'interface Angular décrite ci-dessous.
- Le modèle d'embedding peut être téléchargé par Sentence Transformers au premier traitement si le cache local n'est pas déjà rempli; il n'est pas téléchargé à chaque job si le cache est conservé.

## Interface frontend

L’écran Angular `frontend/src/app/documents/document-management.component.*` consomme les routes de gestion : recherche et filtre par statut, ajout PDF/DOCX, modification des métadonnées, liste et téléchargement des versions, publication, retrait, journal d’audit et relance des traitements échoués. Le statut des traitements est actualisé périodiquement. Le service HTTP est isolé dans `frontend/src/app/services/document-management.service.ts`.

L’onglet « Documents institutionnels » est disponible dans l’espace Responsable ; l’Administrateur y accède depuis sa navigation. L’interface et l’espace Administrateur utilisent la palette bleue et blanche des pages de connexion et candidat. La route `/documents` filtre les rôles côté interface ; l’API garde le contrôle d’accès effectif.
