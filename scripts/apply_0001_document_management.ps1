<#
.SYNOPSIS
    Application securisee de la migration 0001_document_management sur Prisma PostgreSQL 17.

.DESCRIPTION
    Script DEFENSIF et NON DESTRUCTIF pour l'operationnelle :
      - aucune connexion en ecriture avant la fin de TOUS les controles prealables ;
      - aucun demarrage du backend, aucun DOWN, aucun prisma db push / migrate deploy ;
      - identifiants lus par Python (python-dotenv) puis injectes dans un fichier
        temporaire protege par ACL AVANT toute ecriture, monte en lecture seule dans
        le conteneur et source par le shell du conteneur (pas de docker --env-file,
        pas d'URL ni de secret en argv) ;
      - nettoyage systematique du fichier temporaire dans le bloc finally ;
      - erreurs affichees sous forme expurgee (jamais d'URL ni de mot de passe).

    Compatible Windows PowerShell 5.1 et PowerShell 7 (aucune syntaxe PS7-specifique).
#>

$ErrorActionPreference = 'Stop'

# =====================================================================
# Fonctions utilitaires
# =====================================================================

function Write-SafeError {
    param([string]$Message)
    if ([string]::IsNullOrWhiteSpace($Message)) { $Message = 'erreur sans detail' }
    $safe = $Message
    # Expurge les URL PostgreSQL et les affectations sensibles avant affichage.
    $safe = [regex]::Replace($safe, '(?i)postgres(?:ql)?://[^\s''"]+', '<URL_REDACTEE>')
    $safe = [regex]::Replace($safe, '(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[=:]\s*[^\s;,''"]+', '$1=<REDACTE>')
    $safe = [regex]::Replace($safe, '(?i)\b(PGPASSWORD|PGSSLROOTCERT|DATABASE_URL_DIRECT|DATABASE_URL)\b\s*=\s*[^\s;,''"]+', '$1=<REDACTE>')
    if ($safe.Length -gt 400) { $safe = $safe.Substring(0, 400) + '...[tronque]' }
    Write-Host "ERREUR_EXPURGEE: $safe"
}

function Remove-TempEnvFile {
    # Supprime UNIQUEMENT le fichier prisma_pg_*.env cree par ce script.
    if ([string]::IsNullOrWhiteSpace($script:EnvFile)) { return }
    $allowed = Join-Path $env:TEMP 'prisma_pg_*.env'
    if ($script:EnvFile -notlike $allowed) { return }
    if (Test-Path -LiteralPath $script:EnvFile -PathType Leaf) {
        Remove-Item -LiteralPath $script:EnvFile -Force -ErrorAction SilentlyContinue
    }
}

function New-SecureTempEnvFile {
    param([string]$Path)

    # 1) Creer le fichier vide.
    New-Item -Path $Path -ItemType File -Force | Out-Null

    # 2) Restreindre l'ACL AVANT toute ecriture de donnees sensibles.
    $principal = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    icacls $Path /inheritance:r /grant:r "${principal}:(R,W)" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "Restriction ACL du fichier temporaire echouee"
    }

    # 3) Verifier que l'utilisateur courant est bien le seul principal autorise.
    $acl = Get-Acl -LiteralPath $Path
    $owner = [string]$acl.Owner
    $accessRules = @($acl.Access | Where-Object { -not $_.IsInherited })
    $currentSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    foreach ($rule in $accessRules) {
        $ruleSid = ''
        try { $ruleSid = $rule.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value } catch { $ruleSid = [string]$rule.IdentityReference }
        if ($ruleSid -ne $currentSid) {
            Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
            throw "ACL du fichier temporaire non conforme"
        }
    }
    if ($accessRules.Count -lt 1) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "ACL du fichier temporaire vide ou non verifiable"
    }

    # Retourner uniquement le nom de principal pour les logs internes (jamais affiche).
    return $principal
}

function Invoke-PrismaPsql {
    param(
        [string]$Sql,
        [string]$File
    )

    # Le fichier d'environnement est monte en lecture seule et source DANS le conteneur.
    # Aucune valeur sensible n'est passee en argument Docker ni via --env-file.
    $envMount = "${EnvFileFwd}:/run/prisma_pg.env:ro"
    $migMount = "$ProjectRootFwd/migrations:/migrations:ro"
    # set -a exporte les variables definies pendant le chargement, . lit le fichier,
    # set +a restaure le comportement, puis exec remplace le shell par psql.
    $psqlCmd = 'set -eu; set -a; . /run/prisma_pg.env; set +a; exec psql -X -q -v ON_ERROR_STOP=1'
    # Echappement POSIX single-quote: ' devient '\'' (ferme quote, backslash-quote, ouvre quote).
    # En PowerShell, "\" dans une chaine double-quotee est un backslash literal.
    if ($File) {
        $safeFile = $File -replace "'", "'\''"
        $psqlCmd += " -f '$safeFile'"
    } else {
        $safeSql = $Sql -replace "'", "'\''"
        $psqlCmd += " -Atqc '$safeSql'"
    }

    & docker run --rm -v $envMount -v $migMount postgres:17-alpine sh -c $psqlCmd
    if ($LASTEXITCODE -ne 0) { throw "psql a echoue (code $LASTEXITCODE)" }
}

function Get-PsqlScalar {
    param([string]$Sql)
    $value = Invoke-PrismaPsql -Sql $Sql
    return (($value | Out-String).Trim())
}

# =====================================================================
# Etape 1 : initialisation (aucune ecriture)
# =====================================================================

$ProjectRoot   = 'C:\visiora\SmartCampus-AI-TeamAla'
Set-Location -LiteralPath $ProjectRoot
$ProjectRootFwd = $ProjectRoot.Replace('\','/')
$Backup        = Join-Path $ProjectRoot 'backups\smartcampus_prisma_backup_2026-11-23.dump'
$ExpectedSha   = 'b43c3de02441284de3efa5f6d0a30fe921958cf95b7d30341bf5554d855e5a42'
$MigrationFile = '/migrations/0001_document_management_up.sql'
$EnvFile       = Join-Path $env:TEMP ("prisma_pg_{0}.env" -f [guid]::NewGuid().ToString('N'))
$EnvFileFwd    = $EnvFile.Replace('\','/')

try {
    # -----------------------------------------------------------------
    # Etape 2 : sauvegarde et empreinte
    # -----------------------------------------------------------------
    if (-not (Test-Path -LiteralPath $Backup -PathType Leaf)) { throw "Sauvegarde absente" }
    $sha = (Get-FileHash -LiteralPath $Backup -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($sha -ne $ExpectedSha) { throw "SHA256 de la sauvegarde invalide" }
    Write-Host "BACKUP_SHA256_OK"

    # -----------------------------------------------------------------
    # Etape 3 : Docker disponible et aucun service Compose actif
    # -----------------------------------------------------------------
    & docker version --format '{{.Server.Version}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Docker n'est pas disponible" }
    $activeServices = @(docker compose ps -q)
    if ($LASTEXITCODE -ne 0) { throw "docker compose ps a echoue" }
    if ($activeServices.Count -gt 0) { throw "Des services Compose sont actifs : arret de la procedure" }
    Write-Host "DOCKER_OK_COMPOSE_NO_ACTIVE_SERVICE"

    # -----------------------------------------------------------------
    # Etape 4 : CREATE_TABLES_ON_STARTUP=false effectif
    # -----------------------------------------------------------------
    $composeJson = (docker compose config --format json) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "docker compose config a echoue" }
    $composeConfig = $composeJson | ConvertFrom-Json
    $flag = [string]$composeConfig.services.backend.environment.CREATE_TABLES_ON_STARTUP
    if ($flag.Trim().ToLowerInvariant() -ne 'false') { throw "CREATE_TABLES_ON_STARTUP doit etre false" }
    Write-Host "CREATE_TABLES_ON_STARTUP_FALSE"

    # -----------------------------------------------------------------
    # Etape 5 : fichier temporaire securise AVANT ecriture sensible
    # -----------------------------------------------------------------
    # Le fichier est cree vide puis son ACL est restreinte avant toute ecriture.
    [void](New-SecureTempEnvFile -Path $EnvFile)
    Write-Host "TEMP_ENV_FILE_SECURED"

    # -----------------------------------------------------------------
    # Etape 6 : extraction securisee des parametres libpq
    # -----------------------------------------------------------------
    $env:PROJECT_ROOT    = $ProjectRoot
    $env:PRISMA_ENV_FILE = $EnvFile

@'
import os
from pathlib import Path
from urllib.parse import urlparse, parse_qsl, unquote
from dotenv import dotenv_values

root = Path(os.environ["PROJECT_ROOT"])
values = dotenv_values(root / ".env", encoding="utf-8-sig")

# Exigence : DATABASE_URL_DIRECT uniquement, aucun fallback.
if "DATABASE_URL_DIRECT" not in values:
    raise SystemExit("DATABASE_URL_DIRECT absent de .env - arret")

url = (values["DATABASE_URL_DIRECT"] or "").strip()
if not url or "://" not in url:
    raise SystemExit("DATABASE_URL_DIRECT vide ou invalide - arret")

scheme, rest = url.split("://", 1)
scheme = scheme.split("+", 1)[0]
if scheme not in ("postgres", "postgresql"):
    raise SystemExit("Cible non PostgreSQL - arret")

p = urlparse("postgresql://" + rest)
q = dict(parse_qsl(p.query))

env = {
    "PGHOST":     unquote(p.hostname or ""),
    "PGPORT":     str(p.port or 5432),
    "PGUSER":     unquote(p.username or ""),
    "PGDATABASE": unquote((p.path or "").lstrip("/")),
}
if p.password:
    env["PGPASSWORD"] = unquote(p.password)

# Mapping libpq verifie (noms presents dans libpq.so.5 de PostgreSQL 17).
for src, dst in {
    "sslmode": "PGSSLMODE",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "options": "PGOPTIONS",
    "application_name": "PGAPPNAME",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
}.items():
    if q.get(src):
        env[dst] = q[src]

# Un chemin de certificat Windows ne peut pas etre passe tel quel au conteneur Linux.
if q.get("sslrootcert"):
    raise SystemExit(
        "sslrootcert present dans DATABASE_URL_DIRECT : chemin Windows incompatible "
        "avec le conteneur Linux. Monter le certificat en lecture seule puis definir "
        "PGSSLROOTCERT avec un chemin Linux, ou retirer sslrootcert de l'URL."
    )

if not all(env.get(k) for k in ("PGHOST", "PGUSER", "PGDATABASE")):
    raise SystemExit("Parametres de connexion incomplets - arret")

# Validation stricte pour le format de fichier shell source (pas d'env-file Docker).
# Les valeurs sont ecrites comme KEY='value' avec echappement POSIX des quotes simples.
allowed_name = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789")
for k, v in env.items():
    if not k or any(c not in allowed_name for c in k):
        raise SystemExit("Nom de variable PG* invalide - arret")
    if "\x00" in v or "\n" in v or "\r" in v:
        raise SystemExit(
            "Valeur de connexion incompatible avec un transport securise "
            "(caractere de controle interdit) - arret avant connexion"
        )

def sh_quote(value):
    # Encodage POSIX single-quote : ' -> '\''
    return "'" + value.replace("'", "'\\''") + "'"

out = Path(os.environ["PRISMA_ENV_FILE"])
# Ecriture explicite dans le fichier existant (ACL deja restreinte par PowerShell).
with out.open("w", encoding="utf-8", newline="\n") as f:
    for k, v in env.items():
        f.write(f"{k}={sh_quote(v)}\n")

# Seul un jeton d'etat est affiche : jamais l'URL ni les identifiants.
print("CREDENTIALS_PREPARED")
'@ | python -

    if ($LASTEXITCODE -ne 0) { throw "Preparation des parametres de connexion echouee" }
    Write-Host "CONNECTION_PARAMS_READY"

    # -----------------------------------------------------------------
    # Etape 7 : controles SQL en lecture seule AVANT toute ecriture
    # -----------------------------------------------------------------
    $currentSchema = Get-PsqlScalar 'SELECT current_schema();'
    if ($currentSchema -ne 'public') { throw "Schema courant inattendu" }

    $pgVersion = Get-PsqlScalar 'SELECT version();'
    if ($pgVersion -notmatch 'PostgreSQL 17\.') { throw "Version PostgreSQL non 17.x" }

    $ragCount = Get-PsqlScalar 'SELECT COUNT(*) FROM public.rag_chunks;'
    if ($ragCount -ne '58') { throw "rag_chunks doit contenir 58 lignes" }

    $docCount = Get-PsqlScalar 'SELECT COUNT(*) FROM public.documents;'
    if ($docCount -ne '0') { throw "documents doit etre vide" }

    $vectorExt = Get-PsqlScalar "SELECT extname FROM pg_extension WHERE extname='vector';"
    if ($vectorExt -ne 'vector') { throw "Extension vector absente" }

    # Le type embedding doit etre exactement vector(768) AVANT toute ecriture.
    $embeddingTypeBefore = Get-PsqlScalar "SELECT format_type(a.atttypid,a.atttypmod) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='rag_chunks' AND a.attname='embedding';"
    if ($embeddingTypeBefore -ne 'vector(768)') { throw "Type embedding avant migration inattendu (attendu vector(768))" }

    # Colonnes utilisees par l'empreinte RAG.
    $ragColumnsSql = @'
SELECT column_name FROM information_schema.columns
 WHERE table_schema='public' AND table_name='rag_chunks'
 ORDER BY column_name;
'@
    $actualRagColumns = @(Invoke-PrismaPsql -Sql $ragColumnsSql | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $requiredRagColumns = @('chunk_id','created_at','source_file','institution','entity_id','chunk_type','content','metadata','embedding')
    $missingRagColumns = @($requiredRagColumns | Where-Object { $_ -notin $actualRagColumns })
    if ($missingRagColumns.Count -gt 0) { throw "Colonnes rag_chunks manquantes" }

    # Reference complete des index existants de public.rag_chunks (HNSW et GIN inclus).
    $ragBaselineRows = @(Invoke-PrismaPsql -Sql "SELECT indexname || '~~~' || indexdef FROM pg_indexes WHERE schemaname='public' AND tablename='rag_chunks' ORDER BY indexname;" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $ragBaselineNames = @($ragBaselineRows | ForEach-Object { ($_ -split '~~~', 2)[0] })
    $ragIndexDefsBefore = @($ragBaselineRows | ForEach-Object { ($_ -split '~~~', 2)[1] })
    $indexBeforeText = ($ragIndexDefsBefore -join "`n")
    if ($indexBeforeText -notmatch 'USING hnsw' -or $indexBeforeText -notmatch 'USING gin') { throw "Index HNSW/GIN absents avant migration" }

    # Table de suivi : absente, ou presente sans la version 0001.
    $trackingExists = Get-PsqlScalar "SELECT to_regclass('public.schema_migrations');"
    if ($trackingExists -eq 'public.schema_migrations') {
        $already = Get-PsqlScalar "SELECT COUNT(*) FROM public.schema_migrations WHERE version='0001';"
        if ($already -ne '0') { throw "Migration 0001 deja enregistree - aucun relancement" }
    }

    $digestSql = @'
SELECT md5(string_agg(d, ',' ORDER BY chunk_id)) FROM (
 SELECT chunk_id, md5(source_file||'|'||institution||'|'||coalesce(entity_id,'')||'|'||chunk_type||'|'||
 content||'|'||coalesce(metadata::text,'')||'|'||embedding::text||'|'||coalesce(extract(epoch from created_at)::text,'')) d
 FROM public.rag_chunks) s
'@
    $digestBefore = Get-PsqlScalar $digestSql
    Write-Host "PRECHECKS_OK"

    # -----------------------------------------------------------------
    # Etape 8 : APPLICATION DE LA MIGRATION (unique ecriture dans la base)
    # -----------------------------------------------------------------
    Invoke-PrismaPsql -File $MigrationFile
    Write-Host "MIGRATION_UP_APPLIED"

    # -----------------------------------------------------------------
    # Etape 9 : verifications post-migration
    # -----------------------------------------------------------------
    $trackingAfter = Get-PsqlScalar "SELECT to_regclass('public.schema_migrations');"
    if ($trackingAfter -ne 'public.schema_migrations') { throw "schema_migrations absent apres migration" }

    $versionCount = Get-PsqlScalar "SELECT COUNT(*) FROM public.schema_migrations WHERE version='0001';"
    if ($versionCount -ne '1') { throw "Version 0001 absente ou duplicate" }

    $ragCountAfter = Get-PsqlScalar 'SELECT COUNT(*) FROM public.rag_chunks;'
    if ($ragCountAfter -ne '58') { throw "rag_chunks apres migration invalide" }

    $embeddingType = Get-PsqlScalar "SELECT format_type(a.atttypid,a.atttypmod) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='rag_chunks' AND a.attname='embedding';"
    if ($embeddingType -ne 'vector(768)') { throw "Type embedding inattendu" }

    # Comparaison exacte des definitions des index preexistants. Les index additifs
    # ix_rag_chunks_* crees par le UP sont volontairement exclus du compare.
    $ragIndexDefsAfter = @()
    foreach ($idxName in $ragBaselineNames) {
        $def = Get-PsqlScalar "SELECT indexdef FROM pg_indexes WHERE schemaname='public' AND tablename='rag_chunks' AND indexname='$idxName';"
        if ([string]::IsNullOrWhiteSpace($def)) { throw "Index preexistant absent apres migration" }
        $ragIndexDefsAfter += $def
    }
    $indexAfterText = ($ragIndexDefsAfter -join "`n")
    if ($indexAfterText -notmatch 'USING hnsw' -or $indexAfterText -notmatch 'USING gin') { throw "Index HNSW/GIN manquants apres migration" }
    if ($indexBeforeText -cne $indexAfterText) { throw "Definition d'index rag_chunks modifiee" }

    $docVersions = Get-PsqlScalar 'SELECT COUNT(*) FROM public.document_versions;'
    if ($docVersions -ne '0') { throw "document_versions non vide" }
    $syncJobs = Get-PsqlScalar 'SELECT COUNT(*) FROM public.document_sync_jobs;'
    if ($syncJobs -ne '0') { throw "document_sync_jobs non vide" }

    $enumCount = Get-PsqlScalar "SELECT COUNT(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public' AND t.typname IN ('document_statut','document_version_statut','sync_operation','sync_statut','rag_chunk_statut');"
    if ($enumCount -ne '5') { throw "Nombre d'ENUM inattendu" }

    # Verification par noms exacts (pas seulement par comptage).
    $expectedFunctions = @(
        'smartcampus_mark_chunks_deleted_document',
        'smartcampus_mark_chunks_deleted_document_bd',
        'smartcampus_mark_chunks_deleted_sync_job',
        'smartcampus_mark_chunks_deleted_version',
        'smartcampus_mark_chunks_deleted_version_bd',
        'smartcampus_rag_chunk_prevent_orphan',
        'smartcampus_recover_stale_sync_jobs',
        'smartcampus_soft_delete_document',
        'smartcampus_soft_delete_version'
    )
    foreach ($fn in $expectedFunctions) {
        $exists = Get-PsqlScalar "SELECT COUNT(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname='$fn';"
        if ($exists -ne '1') { throw "Fonction attendue absente ou dupliquee : $fn" }
    }
    $funcCount = Get-PsqlScalar "SELECT COUNT(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname LIKE 'smartcampus_%';"
    if ($funcCount -ne '9') { throw "Nombre total de fonctions smartcampus_* inattendu" }

    $expectedTriggers = @(
        @{ Name = 'trg_documents_ai_statut_chunks';             Table = 'documents' },
        @{ Name = 'trg_documents_bd_chunks';                    Table = 'documents' },
        @{ Name = 'trg_document_versions_au_statut_chunks';     Table = 'document_versions' },
        @{ Name = 'trg_document_versions_bd_chunks';            Table = 'document_versions' },
        @{ Name = 'trg_sync_jobs_au_delete_success_chunks';     Table = 'document_sync_jobs' },
        @{ Name = 'trg_rag_chunks_bu_prevent_orphan';          Table = 'rag_chunks' }
    )
    foreach ($tg in $expectedTriggers) {
        $tgName = [string]$tg.Name
        $tgTable = [string]$tg.Table
        $exists = Get-PsqlScalar "SELECT COUNT(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal AND n.nspname='public' AND c.relname='$tgTable' AND t.tgname='$tgName';"
        if ($exists -ne '1') { throw "Trigger attendu absent ou duplique : $tgName" }
    }
    $trigCount = Get-PsqlScalar "SELECT COUNT(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal AND n.nspname='public' AND c.relname IN ('documents','document_versions','document_sync_jobs','rag_chunks');"
    if ($trigCount -ne '6') { throw "Nombre total de triggers inattendu" }
    $dateType = Get-PsqlScalar "SELECT data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='documents' AND column_name='date_ajout';"
    if ($dateType -ne 'timestamp with time zone') { throw "date_ajout n'est pas TIMESTAMPTZ" }

    $digestAfter = Get-PsqlScalar $digestSql
    if ($digestBefore -ne $digestAfter) { throw "Les 58 chunks RAG ont ete modifies" }

    Write-Host "POSTCHECKS_OK"

} catch {
    # Message expurge : aucune valeur d'URL, de mot de passe ou de certificat.
    Write-SafeError $_.Exception.Message
    Write-Host "ATTENTION: si l'echec survient pendant les postcontroles, la migration a pu etre COMMITee."
    Write-Host "NE PAS RELANCER AUTOMATIQUEMENT. Verifier schema_migrations version 0001 avant toute action."
    throw "Arret de la procedure suite a une erreur (details expurges)."
} finally {
    # Nettoyage systematique, y compris en cas d'echec avant ou apres la migration.
    Remove-TempEnvFile
    Write-Host "TEMP_ENV_FILE_CLEANED"
}
