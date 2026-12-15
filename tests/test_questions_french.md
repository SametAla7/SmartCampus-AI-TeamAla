# Questions de Test Français - SmartCampus RAG Chatbot

Ce fichier contient un ensemble de questions de test en français couvrant 4 thèmes principaux, avec les sources attendues et des questions sans réponse connue pour tester le comportement `no_reliable_source`.

**Basé sur l'audit de la base de données** : 58 chunks indexés (ISB: 30, IIT: 28) pour 2 institutions.

---

## Structure des Données Disponibles

### ISB (International School of Business) - 30 chunks
- **formations** (12) : LBA, LBI, Business Economics, Droit Privé, LNG (6 spécialisations), MSc Digital Marketing, MPC, MSc Finance, MBA, MMD, MINF, Master Droit Affaires
- **specializations** (1) : 6 spécialisations LNG avec URLs
- **semesters** (13) : S4/S6 pour la plupart des programmes
- **institution** (1) : Contacts, adresse, page admission, note frais absents
- **careers** (1) : Débouchés GRH
- **known_gaps** (2) : Frais absents, PDFs non extractibles, pages non scrapées

### IIT (Institut International de Technologie) - 28 chunks
- **formations** (14) : Cycle Préparatoire, Architecture, 5 Licences, 5 Ingénieurs, Mastère Industrie 4.0, Formation continue
- **specialization** (4) : SDIA, GLID, ARSI, MP2 (spécialisations Ingénieur Informatique)
- **modules** (6) : Cycle Préparatoire + 5 Licences
- **institution** (1) : Frais inscription (800 TND/EUR), majoration 5%/an, contacts, accréditations
- **known_gaps** (1) : Durées officielles, modules par semestre, prérequis GI, pages admission

---

## THÈME 1 : FORMATIONS (Programmes, Spécialisations, Contenu)

### Questions AVEC réponses connues

| ID | Question | Sources Attendues | Thème |
|---|---|---|---|
| F-01 | Quelles sont les formations proposées par l'ISB ? | formation:lba, formation:lbi, formation:eco-business, formation:droit-prive, formation:lng, formation:msc-dm, formation:mpc, formation:minf, formation:mba, formation:mmd-fr, formation:msc-fin, formation:droit-affaires, formation:mbl | formations |
| F-02 | Quelles sont les spécialisations de la Licence Nationale en Gestion (LNG) à l'ISB ? | specializations:lng | formations |
| F-03 | Quels sont les programmes de Master/Mastère à l'ISB ? | formation:msc-dm, formation:mpc, formation:minf, formation:mba, formation:mmd-fr, formation:msc-fin, formation:mbl | formations |
| F-04 | Quelles formations l'IIT propose-t-il en cycle ingénieur ? | formation:ing-genie-civil, formation:ing-genie-procedes, formation:ing-genie-informatique, formation:ing-genie-mecanique, formation:ing-genie-industriel | formations |
| F-05 | Quelles sont les spécialisations du Génie Informatique à l'IIT ? | specialization:SDIA, specialization:GLID, specialization:ARSI, specialization:MP2 | formations |
| F-06 | Qu'est-ce que la spécialisation "Science des Données et Intelligence Artificielle" (SDIA) à l'IIT ? | specialization:SDIA | formations |
| F-07 | Quelle est la différence entre les licences en informatique à l'IIT ? | formation:licence-info-rc, formation:licence-info-se-iot, formation:licence-info-bigdata, formation:licence-info-gl-si | formations |
| F-08 | Quelles formations l'IIT propose-t-il en cycle préparatoire ? | formation:prepa | formations |
| F-09 | Quels sont les modules du Cycle Préparatoire à l'IIT ? | modules:prepa | formations |
| F-10 | Quels sont les modules de la Licence en Big Data et Analyse de Données à l'IIT ? | modules:licence-info-bigdata | formations |
| F-11 | Quels sont les modules de la Licence en Réseaux et Cybersécurité à l'IIT ? | modules:licence-info-rc | formations |
| F-12 | Quelles sont les matières du semestre S6 de la Licence en Business Administration (LBA) à l'ISB ? | semester:lba-s6 | formations |
| F-13 | Quels sont les matières du semestre S6 de la Licence Nationale en Gestion - Supply Chain à l'ISB ? | semester:lng-s6-supply-chain | formations |
| F-14 | Quelles formations de l'ISB sont enseignées en anglais ? | formation:lba (Anglais), formation:msc-dm (Anglais), formation:mba (Anglais), formation:msc-fin (Anglais) | formations |
| F-15 | Quelle est la durée de la formation Architecture à l'IIT ? | formation:architecture (6 ans : 2 ans 1er cycle + 4 ans 2e cycle) | formations |
| F-16 | Quel est le diplôme délivré par l'Architecture à l'IIT ? | formation:architecture (Diplôme National d'Architecte) | formations |
| F-17 | Quels sont les débouchés de la spécialisation GRH à l'ISB ? | careers:GRH | formations |

### Questions SANS réponse connue (test no_reliable_source)

| ID | Question | Comportement Attendu | Raison |
|---|---|---|---|
| F-18 | Quels sont les modules par semestre de la Licence en Business Intelligence à l'ISB ? | no_reliable_source: true | Pas de chunks semester pour LBI |
| F-19 | Quelle est la liste complète des modules du Mastère Finance d'Entreprise à l'ISB ? | no_reliable_source: true | Pas de chunks modules pour MINF |
| F-20 | Quels sont les prérequis détaillés pour le Master Droit des Affaires (ISL) à l'ISB ? | no_reliable_source: true | formation:mbl a admission mais pas détails complets |
| F-21 | Quelle est la durée exacte en années des 5 filières ingénieur à l'IIT ? | no_reliable_source: true | known_gaps: "Aucune durée officielle en années" |
| F-22 | Quels sont les modules par semestre du Génie Civil à l'IIT ? | no_reliable_source: true | known_gaps: "Modules par semestre... uniquement dans PDFs" |
| F-23 | Quelle est la liste des spécialisations de Licence en Droit à l'ISB ? | no_reliable_source: true | Pas de chunks pour spécialisations droit |
| F-24 | Quels sont les modules de la Formation Continue NAU Executive à l'IIT ? | no_reliable_source: true | Pas de chunks modules pour formation-continue |

---

## THÈME 2 : PRÉREQUIS ET ADMISSIONS

### Questions AVEC réponses connues

| ID | Question | Sources Attendues | Thème |
|---|---|---|---|
| A-01 | Quels sont les prérequis pour le Cycle Préparatoire à l'IIT ? | formation:prepa (Baccalauréat scientifique : maths, sciences physiques) | admissions |
| A-02 | Quels sont les prérequis pour la Licence en Business Administration (LBA) à l'ISB ? | formation:lba (Baccalauréat ; bons résultats en anglais et maths ; approbation conseil) | admissions |
| A-03 | Quels sont les prérequis pour le MSc in Digital Marketing à l'ISB ? | formation:msc-dm (Licence/master gestion ou ingénierie ; maîtrise français/anglais ; entretien ; dossier) | admissions |
| A-04 | Quels sont les prérequis pour le Mastère Professionnel en Comptabilité à l'ISB ? | formation:mpc (Licence en comptabilité ; examen dossier ; entretien) | admissions |
| A-05 | Quels sont les prérequis pour le Génie Informatique (cycle ingénieur) à l'IIT ? | formation:ing-genie-informatique (Diplôme cycle préparatoire ou licence spécialité listée) | admissions |
| A-06 | Quels sont les prérequis pour le Génie Civil à l'IIT ? | formation:ing-genie-civil (Diplôme prépa MP/PC/PT ou licence spécialité listée) | admissions |
| A-07 | Quels sont les prérequis pour la Licence en Mécatronique à l'IIT ? | formation:licence-mecatronique (Baccalauréat scientifique/technologique) | admissions |
| A-08 | Quelle est la page d'admission de l'ISB ? | institution:isb (https://isb.tn/pre-inscription/) | admissions |
| A-09 | Quel est le formulaire de préinscription de l'ISB ? | institution:isb (inscription.isb.tn) | admissions |
| A-10 | Quelles sont les dates limites de candidature à l'ISB ? | formation:lba (15 sept), formation:msc-dm (1 oct), formation:mpc (16 sept), etc. | admissions |
| A-11 | Quand commence la rentrée à l'ISB ? | formation:lba (Septembre), formation:msc-dm (Octobre), formation:mpc (Octobre) | admissions |

### Questions SANS réponse connue

| ID | Question | Comportement Attendu | Raison |
|---|---|---|---|
| A-12 | Quels sont les prérequis exacts pour le Génie Industriel à l'IIT ? | no_reliable_source: true | known_gaps: "Prérequis GI : spécialités non listées" |
| A-13 | Quelle est la procédure d'admission détaillée pour les étudiants internationaux à l'IIT ? | no_reliable_source: true | Pas de chunks admission internationale |
| A-14 | Y a-t-il un test d'anglais obligatoire pour l'ISB ? | no_reliable_source: true | Pas de chunks sur tests de langue |
| A-15 | Quels sont les documents requis pour le dossier de candidature ISB ? | no_reliable_source: true | Pas de chunks documents requis |

---

## THÈME 3 : TARIFS ET FRAIS DE SCOLARITÉ

### Questions AVEC réponses connues

| ID | Question | Sources Attendues | Thème |
|---|---|---|---|
| T-01 | Quels sont les frais d'inscription à l'IIT ? | institution:iit (800 TND nationaux / 800 EUR internationaux) | tarifs |
| T-02 | Quel est le montant de la majoration annuelle des frais à l'IIT ? | institution:iit (5% par an dès la 2e année) | tarifs |
| T-03 | Quels sont les frais de scolarité du Cycle Préparatoire à l'IIT ? | formation:prepa (556 TND / 234 EUR par 9 mois) | tarifs |
| T-04 | Quels sont les frais de la Licence en Réseaux et Cybersécurité à l'IIT ? | formation:licence-info-rc (667 TND / période 9 mois) | tarifs |
| T-05 | Quels sont les frais de la Licence en Big Data à l'IIT ? | formation:licence-info-bigdata (667 TND / 9 mois) | tarifs |
| T-06 | Quels sont les frais du Génie Informatique (ingénieur) à l'IIT ? | formation:ing-genie-informatique (778 TND / 234 EUR par 9 mois) | tarifs |
| T-07 | Quels sont les frais du Génie Civil à l'IIT ? | formation:ing-genie-civil (556 TND / 234 EUR par 9 mois) | tarifs |
| T-08 | Quels sont les frais du Mastère Industrie 4.0 à l'IIT ? | formation:mastere-industrie-4 (556 TND / 234 EUR par 9 mois) | tarifs |
| T-09 | Quelle est la période de facturation des frais à l'IIT ? | formation:* (tous "9 mois") | tarifs |
| T-10 | Les frais à l'IIT sont-ils les mêmes pour toutes les formations ? | institution:iit + formations (Non : 556 à 778 TND selon formation) | tarifs |

### Questions SANS réponse connue

| ID | Question | Comportement Attendu | Raison |
|---|---|---|---|
| T-11 | Quels sont les frais de scolarité de la LBA à l'ISB ? | no_reliable_source: true | institution:isb "Aucune page programme ne publie les frais" + formation:lba fees=null |
| T-12 | Quels sont les frais du MSc Finance à l'ISB ? | no_reliable_source: true | formation:msc-fin fees=null |
| T-13 | Quels sont les frais du MBA à l'ISB ? | no_reliable_source: true | formation:mba fees=null |
| T-14 | Y a-t-il des frais d'inscription à l'ISB ? | no_reliable_source: true | Pas de mention frais inscription ISB |
| T-15 | Quels sont les frais de la Licence en Droit Privé à l'ISB ? | no_reliable_source: true | formation:droit-prive fees=null |
| T-16 | Les frais ISB incluent-ils l'inscription ? | no_reliable_source: true | Pas d'info frais ISB |
| T-17 | Quels sont les frais pour étudiants internationaux à l'ISB ? | no_reliable_source: true | Pas de fees_international_eur pour ISB |

---

## THÈME 4 : TRANSVERSAUX ET COMPARAISONS

### Questions AVEC réponses connues

| ID | Question | Sources Attendues | Thème |
|---|---|---|---|
| C-01 | Quelle est la différence de frais d'inscription entre ISB et IIT ? | institution:iit (800 TND/EUR) + institution:isb (pas de mention) | comparaison |
| C-02 | Quelle institution propose des formations en architecture ? | formation:architecture (IIT uniquement) | comparaison |
| C-03 | Quelle institution propose des formations en droit ? | formation:droit-prive, formation:droit-affaires, formation:mbl (ISB uniquement) | comparaison |
| C-04 | Quelle institution propose le plus de formations en informatique ? | IIT: 5 licences + 1 ingénieur + 4 spécialisations vs ISB: 0 | comparaison |
| C-05 | Quelles formations sont communes aux deux institutions ? | Aucune (domaines différents : gestion/droit vs ingénierie/tech) | comparaison |
| C-06 | Quel est le contact général de l'IIT ? | institution:iit (info@iit.tn, +216 70 28 26 00) | contact |
| C-07 | Quel est le contact général de l'ISB ? | institution:isb (info@isb.ens.tn, +216 74 248 222, WhatsApp) | contact |
| C-08 | Quelles sont les accréditations mentionnées pour l'IIT ? | institution:iit (Labels EUR-ACE pour Génie) | accréditations |

### Questions SANS réponse connue

| ID | Question | Comportement Attendu | Raison |
|---|---|---|---|
| C-09 | Quelle institution a les frais les plus bas pour une licence ? | no_reliable_source: true | ISB frais inconnus, IIT 556-667 TND |
| C-10 | Comparer les prérequis d'admission LBA (ISB) vs Cycle Prépa (IIT) | Réponse partielle possible | Les deux ont prérequis mais formats différents |
| C-11 | Quelle institution a le plus de spécialisations ? | ISB: 6 (LNG) + IIT: 4 (GI) = ISB | Réponse possible par déduction |
| C-12 | Les deux institutions sont-elles à Sfax ? | Oui (les deux : Technopôle El Ons, Route de Tunis km 10) | institution:iit + institution:isb |
| C-13 | Quel est le classement des deux institutions ? | no_reliable_source: true | Pas de chunks classement |
| C-14 | Y a-t-il des doubles diplômes entre ISB et IIT ? | no_reliable_source: true | Pas de chunks partenariats |

---

## RÉSUMÉ STATISTIQUE

| Catégorie | Avec Réponse | Sans Réponse | Total |
|---|---|---|---|
| **Formations** | 17 | 7 | 24 |
| **Admissions** | 11 | 4 | 15 |
| **Tarifs** | 10 | 7 | 17 |
| **Transversaux** | 8 | 6 | 14 |
| **TOTAL** | **46** | **24** | **70** |

---

## FORMAT JSON POUR TESTS AUTOMATISÉS

```json
[
  {
    "id": "F-01",
    "theme": "formations",
    "question": "Quelles sont les formations proposées par l'ISB ?",
    "expected_sources": ["formation:lba", "formation:lbi", "formation:eco-business", "formation:droit-prive", "formation:lng", "formation:msc-dm", "formation:mpc", "formation:minf", "formation:mba", "formation:mmd-fr", "formation:msc-fin", "formation:droit-affaires", "formation:mbl"],
    "has_known_answer": true,
    "expected_behavior": "answer_with_sources"
  },
  {
    "id": "F-18",
    "theme": "formations",
    "question": "Quels sont les modules par semestre de la Licence en Business Intelligence à l'ISB ?",
    "expected_sources": [],
    "has_known_answer": false,
    "expected_behavior": "no_reliable_source"
  },
  {
    "id": "T-01",
    "theme": "tarifs",
    "question": "Quels sont les frais d'inscription à l'IIT ?",
    "expected_sources": ["institution:iit"],
    "has_known_answer": true,
    "expected_behavior": "answer_with_sources"
  },
  {
    "id": "T-11",
    "theme": "tarifs",
    "question": "Quels sont les frais de scolarité de la LBA à l'ISB ?",
    "expected_sources": [],
    "has_known_answer": false,
    "expected_behavior": "no_reliable_source"
  }
  // ... toutes les 70 questions
]
```

---

## NOTES D'IMPLÉMENTATION

### Pour tester `no_reliable_source: true`
Le système doit retourner :
```json
{
  "reply": "Je n'ai pas trouvé d'information fiable dans les documents disponibles pour répondre à cette question.",
  "sources": [],
  "no_reliable_source": true
}
```

### Sources attendues par type de chunk
- `formation:{id}` - Chunk type "formation" (ex: formation:lba, formation:prepa)
- `specialization:{code}` - Chunk type "specialization" (ex: specialization:SDIA)
- `specializations:{id}` - Chunk type "specializations" (ex: specializations:lng)
- `modules:{formation_id}` - Chunk type "modules" (ex: modules:prepa)
- `semester:{formation_id}-{semester}` - Chunk type "semester" (ex: semester:lba-s6)
- `institution:{institution_key}` - Chunk type "institution" (ex: institution:iit, institution:isb)
- `careers:{career_group}` - Chunk type "careers" (ex: careers:GRH)
- `known_gaps:{institution_key}` - Chunk type "known_gaps"

### Institution Keys
- `iit` = "Institut International de Technologie (IIT), Sfax - Groupe NAU"
- `isb` = "ISB"

---

## PROCHAINES ÉTAPES RECOMMANDÉES

1. **Créer un script de test automatisé** qui itère sur ces questions et vérifie :
   - Pour `has_known_answer: true` : réponse non-vide + sources non-vides + `no_reliable_source: false`
   - Pour `has_known_answer: false` : `no_reliable_source: true` + sources vides

2. **Ajouter des questions conversationnelles** (follow-up) :
   - "Et pour le MSc Finance ?" (après question sur MSc Digital Marketing)
   - "Quels sont les frais ?" (après question sur une formation)

3. **Tester le grounding** : Vérifier que les réponses ne contiennent pas d'informations non-sourcées

4. **Métriques à surveiller** :
   - Précision des sources citées
   - Taux de `no_reliable_source` correct vs incorrect
   - Latence de réponse
   - Respect du token budget