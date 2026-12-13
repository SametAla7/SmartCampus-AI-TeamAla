# Migration des rôles Responsable

La version actuelle utilise uniquement les rôles `CANDIDAT`, `RESPONSABLE` et `ADMINISTRATEUR`.

Avant de déployer cette version sur une base PostgreSQL existante, sauvegardez la base puis lancez une fois, depuis la racine du projet et avec le même `.env`/`DATABASE_URL` que l'application :

```powershell
python scripts/migrate_responsable_role.py
```

Le script convertit les anciens comptes `RESPONSABLE_ACADEMIQUE`, `RESPONSABLE_ENTRETIEN` et `DIRECTION` vers `RESPONSABLE`. Il conserve les identifiants des comptes, l'historique des décisions et les assignations de candidatures en renommant `responsable_academique_id` en `responsable_id`.

Cette migration concerne une base PostgreSQL. Elle est transactionnelle et peut être relancée après réussite. N'exécutez pas le nouveau code de l'application contre une ancienne base avant la migration : son enum de rôles n'acceptera plus les anciennes valeurs.

## Décisions de candidature

Les anciennes fonctions académiques de validation, acceptation, rejet et réorientation ne sont plus proposées au rôle Responsable. L'endpoint historique reste réservé à `ADMINISTRATEUR` et les décisions déjà enregistrées sont conservées. À confirmer côté métier : faut-il supprimer aussi cet endpoint et transférer ou archiver les décisions en attente ?
