# Spec : collecte et suivi de la smart-charge Octopus (Intelligent Octopus)

- Tâche : `octopus-smart-charge` · Branche : `florian/octopus-smart-charge` · Version 2 du 2026-12-13 (après revue 2/2)
- Périmètre : intégration `custom_components/octopus_french` (lots 1 et 2) et configuration Home Assistant (lots 3 à 5, plan uniquement).
- Statut : spec, aucun code. Rien n'a été appelé avec les identifiants de Florian, rien n'a été lu ni modifié dans Home Assistant.
- Les réponses à la revue sont en section 16.

## 1. Contexte

Florian est passé sur le contrat « Intelligent Octopus Fixe - Août 26 » le 07/12/2026, avec une Tesla Model Y pilotée par Octopus (`smart_control` actif, état `SMART_CONTROL_CAPABLE`). Octopus peut lancer une recharge (« dispatch ») à n'importe quelle heure, y compris hors heures creuses.

Deux manques aujourd'hui :

1. **Collecte.** L'intégration ne remonte que les dispatches à venir. Une fois terminé, un dispatch disparaît : pas d'historique, pas de kWh, pas d'état « dispatch en cours ».
2. **Coût.** Le suivi de coût côté HA applique le planning HC fixe et ignore l'avantage tarifaire de la recharge pilotée. Le coût affiché est donc surestimé, et le volume chargé sous dispatch est inconnu.

Résultat attendu : savoir à tout instant si un dispatch est en cours, garder l'historique des recharges pilotées avec leurs kWh, et estimer l'avantage tarifaire pour corriger le coût HA.

## 2. État actuel vérifié

### 2.1 Intégration (code lu sur `florian/octopus-smart-charge`, commit `9ea1806`)

| Élément | Constat | Référence |
|---|---|---|
| Version | `manifest.json` annonce **4.4.0** ; le brief indique 4.3.1 chargée dans HA. | `custom_components/octopus_french/manifest.json` |
| Requête dispatches | `flexPlannedDispatches(deviceId)` ne demande que `start` et `end`. | `api/intelligent.py` (`QUERY_FLEX_PLANNED_DISPATCHES`) |
| Réponse en erreur | Sur une réponse HTTP 200 contenant `errors`, `execute_with_auth` journalise et renvoie quand même le résultat ; `get_flex_planned_dispatches` renvoie alors `[]`, indiscernable d'une liste réellement vide. | `octopus_french.py` (`execute_with_auth`), `api/intelligent.py` |
| Dispatches terminés | Aucune requête. `completedDispatches` et `chargingSessions` n'apparaissent nulle part dans le dépôt. | recherche sur `custom_components/` |
| Coordinateur | Rafraîchit toutes les 5 min : `devices`, `vehicleChargingPreferences`, puis un `flexPlannedDispatches` par appareil. Une exception sur l'une des requêtes fait échouer tout le cycle. Une pause quota renvoie les anciennes données ; `async_refresh_devices` ne republie que les appareils. | `coordinator_intelligent.py` |
| Capteur fenêtres | `sensor.<véhicule>_charging_windows` (unique_id `octopus_french_<device_id>_planned_dispatches`) : texte « N programmée(s) » et attributs `dispatches_json`, `next_dispatch`. | `sensor.py` (`OctopusIntelligentPlannedDispatchesSensor`) |
| Capteur binaire | Un seul : `hc_active` par PRM, recalculé chaque minute. Aucun capteur binaire lié aux dispatches. | `binary_sensor.py` |
| État et suspension | L'intégration lit `status.currentState` et `status.isSuspended` ; l'interrupteur « Contrôle intelligent » s'appuie sur `isSuspended`. | `api/intelligent.py` (`QUERY_DEVICES`), `switch.py` |
| Quota API | `async_should_skip_cycle()` lit `rateLimitInfo` au plus tous les 6 cycles et met le polling en pause sous 10 % du budget, sur HTTP 429 ou sur `KT-CT-1199`. Un 429 avec `Retry-After` court est rejoué par le transport. Sur HTTP 400, seul le statut est remonté, sans le code d'erreur GraphQL. | `octopus_french.py` |
| Rafraîchissement forcé | Le service `force_update` déclenche un rafraîchissement du coordinateur Intelligent à la demande. | `__init__.py` |
| Diagnostics | `TO_REDACT` ne contient ni `id` ni `device_id` : l'identifiant du véhicule sort en clair dans le diagnostic actuel. | `diagnostics.py` |
| Persistance | Aucun usage de `homeassistant.helpers.storage.Store`. | recherche `Store(` |
| CI | `ruff check .`, `ruff format --check .`, `pyright`, `pytest`, plus hassfest et HACS. | `.github/workflows/validate.yaml` |

### 2.2 API GraphQL Kraken FR (doc publique, lue le 2026-12-13)

Source : `https://docs.oefr-kraken.energy/graphql/reference/` (pages `queries`, `objects`, `interfaces`, `enums`, `unions`) et `…/graphql/guides/basics/`. **Aucun de ces champs n'a été testé sur le compte de Florian** : leur présence dans le schéma ne prouve pas qu'ils sont activés (erreur possible `KT-CT-1113: Disabled GraphQL field requested`).

| Source | Signature | Champs | Limites documentées |
|---|---|---|---|
| **S1** `completedDispatches` | `completedDispatches(accountNumber: String!): [UpsideDispatchType]` | `start: DateTime!`, `end: DateTime!`, `delta: Decimal` (« Energy in kWh (import has a negative value) »), `meta { location, source }`. `meta.source` est documenté comme présent pour les dispatches planifiés et `null` sinon. | « All completed device dispatches 12 hours behind, in reverse time order. » Par compte, pas par appareil. Aucun type de charge. Erreurs `KT-CT-1111`, `KT-CT-4341`, `KT-CT-1113`. |
| **S2** `chargingSessions` | Champ de `SmartFlexVehicle` et `SmartFlexChargePoint` (interface `ElectricDevice`) : `chargingSessions(first, last, after: DateTime, before: DateTime, sessionTypes: [ChargingSessionType])`. `after` filtre sur le **début** de session. | Connexion `edges { cursor node }` + `pageInfo { hasNextPage endCursor }`. Le nœud est l'interface `DeviceChargingSession` ; le type `SmartFlexChargingSession` ajoute `type: SmartFlexChargingType!` (`SMART`, `BOOST`, `TEST`), `dispatches: [SmartFlexDispatch]`, `problems` (union `SmartFlexChargingError { cause }` / `SmartFlexChargingTruncation { truncationCause … }`). `energyAdded: Energy` et `cost: Money` portent sur la **session**. | Pagination obligatoire, `first` < 100. Fenêtre d'historique non documentée. Sous-champs `Energy { value unit }` et `Money { amountAsMinorUnits currencyDetails { iso4217CurrencyCode } }` relevés par la revue dans la doc publique ; je ne les ai pas relus moi-même. |
| **S3** `flexPlannedDispatches` (déjà utilisée) | `flexPlannedDispatches(deviceId: String!): [SmartFlexDispatch]` | `start`, `end`, `type: SmartFlexChargingType!`, `energyAddedKwh: Decimal` | Erreurs `KT-CT-1111`, `KT-CT-4340`, `KT-CT-1113`. |

Autres faits utiles :

- `SMART_CONTROL_IN_PROGRESS` est documenté ainsi : « smart control (e.g. smart charging) is **scheduled or is currently occurring** ». Ce statut ne prouve donc pas qu'une charge est en cours.
- `plannedDispatches` (par compte) est déprécié : ne pas l'utiliser. `status.current` est déprécié depuis le 2026-11-17 au profit de `currentState`.
- Authentification : jeton JWT Kraken, le même que pour les requêtes existantes.
- Quotas : complexité max 200 par requête (`KT-CT-1188`), 10 000 nœuds (`KT-CT-1189`), 50 000 points par heure pour un utilisateur, limites par champ (`KT-CT-1199`).

### 2.3 Facturation (source citée par la revue, non relue par moi)

La revue cite la FAQ officielle `https://octopusenergy.fr/faq-intelligent-octopus` : un **bonus mensuel** sur les recharges pilotées, en HP **et** en HC, visant 0,08 €/kWh TTC ; le relevé distingue recharge pilotée, recharge rapide et bonus ; le bonus alimente une cagnotte utilisable plus tard. Ma propre lecture de cette page a échoué (contenu chargé par script). Cette FAQ ne prouve pas les conditions particulières du contrat « Août 26 ».

### 2.4 Home Assistant (non vérifié)

Le serveur MCP Home Assistant n'a pas répondu pendant cette session, et la consigne interdit de toucher la prod. Les entités ci-dessous viennent du brief et sont **à confirmer par un inventaire en lecture seule au lot 3** : `select.reseau_octopus*`, `schedule.heures_creuses_octopus`, les `input_number` de tarifs, `sensor.octopus_cout_energie_*`, les automatisations qui basculent les sélecteurs (dont celles de Grok), la borne Lektrico et le Linky.

## 3. Cause de la surestimation et hypothèse de facturation

Le coût HA valorise chaque kWh au tarif HP ou HC du planning fixe. Deux modes de facturation sont possibles :

- **Mode B, hypothèse retenue (à confirmer sur le contrat, question Q1).** Le réseau reste facturé HP/HC selon le planning. Octopus verse ensuite un bonus mensuel sur les seuls kWh de recharge pilotée, qui ramène leur prix à un prix cible `p`. Le coût HA brut est alors juste, et il manque le bonus :

  `bonus(M) = kWh_pilotés_HP(M) × (tarif_HP − p) + kWh_pilotés_HC(M) × (tarif_HC − p)`

  Exemple : 10 kWh pilotés en HP à 0,20 €, 5 kWh pilotés en HC à 0,14 €, `p` = 0,08 € donnent 10 × 0,12 + 5 × 0,06 = **1,50 €**. Une recharge rapide (boost) n'ajoute rien.

- **Mode A, variante conditionnelle.** Toute la consommation du logement passe au tarif creux pendant un dispatch. C'est l'hypothèse du brief (bascule des `utility_meter`). Elle n'est **pas** activée tant que Q1 ne la confirme pas.

Les lots 1 à 3 servent dans les deux modes. Seul le lot 4 dépend de Q1.

## 4. Changement proposé

### 4.1 Vue d'ensemble

```
Kraken FR ── S3 planifiés (5 min) ───┐
          ── S2 sessions (30 min) ───┼─> coordinateur Intelligent ──> Store (sessions, crédits par clé)
          ── S1 terminés (repli) ────┘            │
                                                  ├─> binary_sensor  Smart-charge en cours
                                                  ├─> sensor         Smart-charges terminées (+ totaux par mois de charge)
                                                  ├─> sensor         Énergie smart-charge (kWh, cumul)
                                                  ├─> sensor         Énergie smart-charge hors HC (kWh, cumul)
                                                  └─> événement      octopus_french_dispatch_completed
HA (lots 3-4) : mesure Lektrico par tarif (contrôle) ; bonus estimé (mode B) ou bascule réseau (mode A)
```

### 4.2 Lot 1 : dispatch en cours (intégration)

**Requête.** `QUERY_FLEX_PLANNED_DISPATCHES` demande en plus `type` et `energyAddedKwh`. Le capteur existant `planned_dispatches` ajoute ces deux valeurs à chaque entrée de `dispatches_json` ; ses clés actuelles ne changent pas.

**Réponse S3 exploitable.** Une réponse S3 est exploitable si elle n'a pas de clé `errors` et si `data.flexPlannedDispatches` est une liste, éventuellement vide. Dans tous les autres cas (clé `errors`, `data` absent, champ `null`, exception réseau ou quota), `get_flex_planned_dispatches` lève une exception dédiée. Le coordinateur l'attrape **par appareil** : les fenêtres précédentes de cet appareil sont conservées et le cycle n'échoue pas pour cette raison. Les erreurs d'authentification gardent leur traitement actuel.

**Mémoire des fenêtres.** Par appareil, le coordinateur garde les fenêtres de la dernière réponse exploitable et l'heure de cette réponse (`planned_fetched_at`). Seule une réponse exploitable remplace les fenêtres ; une liste vide exploitable les retire toutes. Une pause quota, un `async_refresh_devices` ou une erreur ne modifient ni les fenêtres ni `planned_fetched_at`. Une fenêtre cesse de compter à son `end`.

**Entité.** `binary_sensor`, un par appareil Intelligent.

| Propriété | Valeur |
|---|---|
| `unique_id` | `octopus_french_<device_id>_dispatch_active` |
| `translation_key` | `dispatch_active` (fr « Smart-charge en cours », en « Smart charge in progress ») |
| `device_class` | `running` |
| Recalcul | à chaque mise à jour du coordinateur et chaque minute (`async_track_time_change(second=0)`) |

**Règle d'état**, évaluée dans cet ordre, avec `now` en UTC :

1. `off` si `isSuspended` est vrai, ou si `currentState` ∈ {`BOOSTING`, `SMART_CONTROL_OFF`, `SMART_CONTROL_NOT_AVAILABLE`, `LOST_CONNECTION`, `RETIRED`, `PENDING_RETIREMENT`}. Le boost et la suspension priment sur toute fenêtre.
2. `on` si une fenêtre mémorisée de type `SMART` vérifie `start <= now < end`.
3. `off` sinon.

Le statut `SMART_CONTROL_IN_PROGRESS` seul ne rend jamais le capteur `on` : il est exposé comme indice dans l'attribut `smart_control_hint`. Les fenêtres `TEST` et `BOOST` ne comptent pas.

Conséquence assumée : un dispatch lancé sans avoir été annoncé par S3 n'est pas détecté en temps réel. Ses kWh sont rattrapés par l'historique du lot 2.

**Disponibilité.** `unavailable` si `planned_fetched_at` est absent ou date de plus de 60 min. L'entité ne reprend pas la règle de `hc_active` fondée sur `last_update_success`. Les consommateurs côté HA traitent `unavailable` comme `off`.

**Attributs.** `current_start`, `current_end` (ISO 8601 UTC, `null` hors fenêtre), `next_start`, `smart_control_hint` (vrai si `currentState == SMART_CONTROL_IN_PROGRESS`), `is_suspended`, `planned_fetched_at`.

### 4.3 Lot 2 : historique des recharges terminées (intégration)

#### Cadence et budget

- Une **collecte** est une opération logique : jusqu'à 5 pages S2 pour un appareil, plus au besoin un appel S1 de repli. Les tentatives HTTP rejouées par le transport (429 court) ne sont pas comptées à part.
- Une collecte démarre au premier cycle après le démarrage, puis seulement si **30 min de temps écoulé** (horloge monotone) séparent du début de la collecte précédente, réussie ou non. Exception unique : une collecte anticipée au premier cycle qui suit la fin d'une fenêtre `SMART` mémorisée, au plus une par fenêtre.
- `force_update` et les cycles sautés pour quota ne déclenchent pas de collecte et ne remettent pas le délai à zéro.
- Un échec de collecte (réseau, quota, 429, erreur GraphQL) ne fait pas échouer le cycle : les entités du lot 1 restent à jour, et la collecte est retentée au créneau suivant.

#### Requête S2

```graphql
query chargingSessions($accountNumber: String!, $deviceId: String!, $after: DateTime!, $first: Int!) {
  devices(accountNumber: $accountNumber, deviceId: $deviceId) {
    id
    ... on SmartFlexVehicle {
      chargingSessions(first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        edges {
          node {
            start
            end
            stateOfChargeChange
            stateOfChargeFinal
            energyAdded { value unit }
            cost { amountAsMinorUnits currencyDetails { iso4217CurrencyCode } }
            ... on SmartFlexChargingSession {
              type
              dispatches { start end type energyAddedKwh }
              problems {
                ... on SmartFlexChargingError { cause }
                ... on SmartFlexChargingTruncation { truncationCause }
              }
            }
          }
        }
      }
    }
    ... on SmartFlexChargePoint {
      # même sélection chargingSessions
    }
  }
}
```

- `first: 20`. `after` vaut le plus ancien de « maintenant − 7 jours » et « curseur de la dernière collecte complète − 48 h ».
- Tant que `hasNextPage` est vrai, la page suivante est demandée avec `after = endCursor`, dans la limite de 5 pages par collecte. Si la limite est atteinte, l'attribut `history_complete` passe à `false` et la collecte suivante reprend au dernier curseur.
- L'ordre de tri et le sens réel de la pagination par date ne sont pas documentés : ils sont à constater à la validation réelle (lot 0). La déduplication rend un rejeu de page inoffensif.
- `sessionTypes` n'est pas passé : toutes les sessions sont lues et classées par leur `type`.

#### Repli sur S1

| Réponse S2 | Traitement |
|---|---|
| `KT-CT-1113`, ou erreur de validation de schéma identifiable dans `errors` | S2 désactivée jusqu'au redémarrage ; appel S1 dans la même collecte. |
| `KT-CT-1188` (complexité) | Nouvelle tentative à la collecte suivante avec `first: 5` et sans `problems` ; si l'erreur persiste, même traitement que `KT-CT-1113`. |
| HTTP 400 non qualifié (le transport ne remonte que le statut) | Compté comme échec S2 ; appel S1 dans la même collecte. S2 n'est désactivée qu'après 3 collectes consécutives en 400. L'implémentation peut enrichir l'exception 400 avec le code d'erreur GraphQL ; dans ce cas la première ligne s'applique. |
| Réseau, quota, 429, 5xx | Pas de repli ; nouvelle tentative au créneau suivant. |

S1 n'est appelée que si le compte a exactement un appareil. Sinon `history_source = none`.

#### Modèle de données

Une **session** est l'unité stockée et l'unité de crédit. Clé : (`device_id`, `start` de la session en UTC à la seconde).

```json
{
  "device_id": "<uuid>",
  "start": "2026-12-12T13:00:00+00:00",
  "end": "2026-12-12T15:00:00+00:00",
  "type": "SMART",
  "source": "charging_sessions",
  "session_energy_kwh": 10.0,
  "cost_minor_units": 150,
  "cost_currency": "EUR",
  "dispatches": [
    {"start": "2026-12-12T13:00:00+00:00", "end": "2026-12-12T13:40:00+00:00", "type": "SMART", "energy_kwh": 4.0},
    {"start": "2026-12-12T14:00:00+00:00", "end": "2026-12-12T15:00:00+00:00", "type": "SMART", "energy_kwh": 6.0}
  ],
  "problems": [],
  "delta_kwh": null,
  "smart_kwh": 10.0,
  "smart_outside_hc_kwh": 10.0,
  "credited_kwh": 10.0,
  "credited_outside_hc_kwh": 10.0,
  "first_seen": "2026-12-12T15:05:02+00:00"
}
```

- `type` vaut `SMART`, `BOOST`, `TEST` ou `UNKNOWN`. `source` vaut `charging_sessions` ou `completed_dispatches`.
- Le coût est stocké **une fois, au niveau de la session**. Aucun coût n'est ventilé sur les dispatches.
- Les dates sont converties en UTC ; une date sans fuseau est lue comme UTC. Une session dont `end` est dans le futur est ignorée.
- Toute session est conservée, quel que soit son type.

**Énergie pilotée d'une session (`smart_kwh`)**, calculée à un seul niveau :

1. Si la session a des dispatches et que tous ceux de type `SMART` ont un `energy_kwh` : somme des `energy_kwh` des dispatches `SMART`.
2. Sinon, si la session est de type `SMART` et que `session_energy_kwh` est connu : `session_energy_kwh`.
3. Sinon `null`.

Une session `BOOST`, `TEST` ou `UNKNOWN` sans dispatch `SMART` a `smart_kwh = 0`.

**Enregistrements S1.** Chaque élément S1 devient une session `source = completed_dispatches`, `type = UNKNOWN`, avec `delta_kwh` conservé **signé**. `session_energy_kwh = −delta` si `delta < 0`, sinon `null`. Une session S1 n'est requalifiée `SMART` que si une fenêtre S3 de type `SMART`, mémorisée pour le même appareil, recouvre son intervalle d'au moins 1 min et qu'aucune fenêtre `BOOST` ne le recouvre. Pour cela, les fenêtres S3 vues sont persistées 48 h. Sans cette corroboration, la session reste `UNKNOWN` et ne crédite rien.

**Priorité de S2.** Si une session S2 du même appareil contient l'intervalle d'une session S1, la session S1 est absorbée : ses montants crédités sont reportés sur la session S2, puis elle est supprimée. Lors d'une mise à jour, tous les champs descriptifs sont remplacés par la dernière valeur de l'API, `type` et `source` compris ; seuls `first_seen` et les montants crédités sont conservés.

**Énergie hors HC (`smart_outside_hc_kwh`).** Chaque intervalle piloté (dispatch `SMART`, ou session entière dans le cas 2) est réparti au prorata de sa durée située hors des plages HC du PRM (`resolve_hc_schedule`, heure locale `Europe/Paris`). Le prorata est recalculé quand un `start` ou un `end` change. Il n'est calculé que si le compte a exactement un PRM électricité avec un planning HC ; sinon `null`. Le prorata suppose une puissance constante : approximation signalée dans la documentation.

#### Crédit des cumuls

Deux cumuls monotones par appareil : énergie pilotée, énergie pilotée hors HC. Pour chaque session et chaque cumul, le `Store` garde le montant déjà crédité. À chaque mise à jour :

`à_ajouter = max(0, valeur_courante − montant_déjà_crédité)` ; le cumul et le montant crédité augmentent de `à_ajouter`.

Une baisse n'est jamais retranchée. L'écart `montant_crédité − valeur_courante`, quand il est positif, est sommé dans l'attribut `overcredited_kwh` et journalisé en `warning`. Exemples : 6,5 → 6 → 6,5 laisse le cumul à 6,5 ; une session de 10 kWh puis ses deux dispatches de 4 et 6 kWh laissent 10. Une session requalifiée `BOOST` après avoir été créditée garde son crédit et augmente `overcredited_kwh`.

#### Persistance

`Store(hass, 1, "octopus_french.dispatches.<entry_id>")`. Contenu : sessions, cumuls par appareil, `overcredited_kwh`, curseur de la dernière collecte complète, fenêtres S3 des 48 dernières heures. Le drapeau « S2 désactivée » n'est pas persisté. Rétention : 400 jours et 2 000 sessions au plus, les plus anciennes d'abord. Les cumuls ne sont jamais recalculés à partir de la liste. Le fichier est supprimé avec l'entrée de configuration.

#### Entités, une série par appareil

| Entité | `unique_id` | État | Détails |
|---|---|---|---|
| Smart-charges terminées | `…_<device_id>_completed_dispatches` | fin de la dernière session `SMART` (`device_class: timestamp`), `unknown` si aucune | Diagnostic. Attributs ci-dessous. |
| Énergie smart-charge | `…_<device_id>_smart_charge_energy` | cumul en kWh | `device_class: energy`, `state_class: total_increasing` |
| Énergie smart-charge hors HC | `…_<device_id>_smart_charge_energy_outside_hc` | cumul en kWh | mêmes classes ; créé seulement si le prorata est calculable |

Attributs de « Smart-charges terminées » : `history_source`, `history_complete`, `history_depth_observed_days` (ancienneté de la plus vieille session rendue par l'API, valeur observée et non garantie), `last_refresh`, `overcredited_kwh`, `sessions` (les 20 dernières, pour rester sous 16 Ko), et quatre totaux **par mois de charge** (mois local du `start` de chaque intervalle piloté, quelle que soit la date de publication) : `smart_kwh_current_month`, `smart_outside_hc_kwh_current_month`, `smart_kwh_previous_month`, `smart_outside_hc_kwh_previous_month`. Un total vaut `null` si une session du mois a un `smart_kwh` ou un prorata `null`, ou si `history_complete` est faux pour ce mois.

Les deux cumuls augmentent à la publication par l'API, pas à l'heure de charge : ils servent aux tableaux de bord. Le rapprochement avec le relevé Octopus utilise les totaux par mois de charge.

#### Événement

`octopus_french_dispatch_completed`, émis une fois par nouvelle clé de session en fonctionnement normal, avec la session comme données. Deux cas n'émettent rien : la mise à jour d'une session existante, et le premier import sur un `Store` vide.

#### Diagnostics

Le diagnostic exporte uniquement un résumé : nombre de sessions, `history_source`, `history_complete`, date de dernière collecte. Les identifiants d'appareil sont masqués partout : valeurs `id` et `device_id`, clés de dictionnaire, identifiants composites comme les `unique_id`, attributs imbriqués. Cela corrige aussi la fuite actuelle.

#### Documentation

README (tableau des entités du véhicule, section « Recharge Intelligente »), CHANGELOG, `strings.json` et `translations/*.json`, en français, dans le style existant.

### 4.4 Lots 3 et 4 : plan côté Home Assistant (rien n'est appliqué par cette spec)

Tout est ajouté dans un fichier de package séparé, par exemple `packages/octopus_smart_charge.yaml`. Les automatisations de Grok restent hors périmètre, quelle que soit la réponse à Q3.

**Lot 3 : mesure Lektrico par tarif (ajouts seulement).**

1. Inventaire en lecture seule : identifiants exacts des sélecteurs, du planning, des tarifs, des capteurs de coût, du capteur d'énergie cumulée de la Lektrico, de sa cadence de mise à jour, et des automatisations qui écrivent dans `select.reseau_octopus*`.
2. Nouveau `utility_meter` **journalier** sur l'énergie de la Lektrico, à trois tarifs : `smart_hors_hc`, `smart_hc`, `hors_smart`. Les totaux mensuels sont des sommes de statistiques.
3. Nouvelle automatisation qui règle ce tarif à chaque changement du capteur du lot 1 ou du planning HC, et au démarrage de HA : `smart_hors_hc` si le capteur est `on` et le planning `off`, `smart_hc` si les deux sont `on`, `hors_smart` sinon (y compris `unavailable`).

Ce lot mesure côté réseau, pertes de charge incluses, les kWh chargés pendant les fenêtres annoncées. Il ne voit pas un dispatch non annoncé et ne reclasse rien après coup : c'est une mesure de contrôle, pas la base du bonus.

**Lot 4, mode B (hypothèse retenue ; dépend du lot 2 ; accord de Florian avant application).**

- Entrée : les totaux par mois de charge du lot 2. `kWh_pilotés_HC = total − hors_HC`, `kWh_pilotés_HP = hors_HC`.
- Nouvel `input_number` pour le prix cible `p` (Q5).
- Capteur modèle `sensor.octopus_bonus_smart_charge_estime` pour le mois en cours et le mois précédent, selon la formule de la section 3.
- Si l'un des deux volumes du mois est `null`, le capteur est `unavailable` (« estimation indisponible ») ; aucune valeur partielle n'est affichée.
- Deux coûts sont exposés séparément : le **coût brut** (`sensor.octopus_cout_energie_*` existant, inchangé) et un nouveau **coût net** = coût brut du mois M − bonus estimé du mois M. Le bonus d'un mois n'est jamais retranché d'un autre mois.
- Les sélecteurs réseau et les automatisations existantes ne sont pas touchés.
- Sans lot 2 exploitable (API indisponible ou volumes `null`), il n'y a pas de repli sur la Lektrico pour le bonus : le capteur reste indisponible et l'écart avec la mesure Lektrico est seulement affiché.

**Lot 4, mode A (variante, seulement si Q1 la confirme).**

- `input_boolean.octopus_smart_charge_garde` pour activer la garde.
- Automatisation « garde » : force `select.reseau_octopus*` sur le tarif HC quand le capteur du lot 1 est `on`, que `schedule.heures_creuses_octopus` est dans un état connu (`on` ou `off`) et vaut `off`. Déclencheurs : changement du capteur, du planning, d'un sélecteur, du booléen, et démarrage de HA.
- Quand le capteur repasse à `off` ou `unavailable`, ou quand le booléen est désactivé, la garde remet chaque sélecteur sur le tarif du planning. La procédure de retour arrière passe par ce booléen, jamais par la désactivation directe de l'automatisation.

**Lot 5 : rapprochement avec le relevé.** Pour un mois M complet, comparer au relevé Octopus du même mois M : kWh de recharge pilotée, kWh de recharge rapide, bonus acquis. Le bonus est comparé à sa date d'acquisition, quelle que soit la date d'utilisation de la cagnotte.

## 5. Cas limites

| Cas | Comportement attendu |
|---|---|
| Statut `SMART_CONTROL_IN_PROGRESS` à 18 h, fenêtre `SMART` à 23 h | `off` à 18 h, `smart_control_hint = true` ; `on` à 23 h. |
| Boost forcé pendant une fenêtre `SMART` | `off` dès que `currentState = BOOSTING` est lu. |
| Suspension du contrôle intelligent | `off` dès que `isSuspended = true` est lu, même dans une fenêtre. |
| Fin de fenêtre avec statut inchangé | `off` à `end`. |
| Dispatch interrompu | La fenêtre disparaît ou raccourcit dans la réponse S3 exploitable suivante, au plus 5 min après. La session terminée porte le `end` réel et la cause quand S2 la donne. |
| Réponse S3 en erreur, `data` nul, pause quota, rafraîchissement des seuls appareils | Fenêtres et `planned_fetched_at` inchangés ; le capteur garde son état, puis devient `unavailable` 60 min après la dernière réponse exploitable. |
| Dispatch non annoncé par S3 | Non détecté en temps réel ; kWh rattrapés par le lot 2 ; côté Lektrico, classés `hors_smart`. |
| Dispatch ou session à cheval sur minuit ou sur un changement de mois | Rattaché au jour et au mois **locaux de son début** pour les totaux par mois de charge. Les cumuls comptent à la publication. |
| Changement d'heure | Comparaisons en UTC ; le prorata hors HC découpe l'intervalle en segments d'heure locale. |
| Intervalle entièrement hors HC / entièrement en HC / à cheval | Hors HC = total / 0 / prorata à la durée. |
| API indisponible | Lot 1 : voir ci-dessus. Lot 2 : rattrapage au retour de l'API dans la limite de la profondeur d'historique réellement servie. |
| Panne plus longue que la profondeur d'historique | Sessions manquantes ; les totaux des mois touchés sont `null` si `history_complete` est faux. Cas signalé dans le README. |
| Plus de 20 sessions dans la fenêtre | Pagination jusqu'à 5 pages ; au-delà, `history_complete = false` et reprise à la collecte suivante. |
| Doublons, rejeu de page | Une seule session par clé, un seul événement, aucun crédit supplémentaire. |
| Énergie qui baisse puis remonte | Crédit plafonné à la valeur maximale vue ; écart dans `overcredited_kwh`. |
| Session d'abord sans détail, puis avec dispatches | Crédit unique au niveau session ; pas de double comptage. |
| S1 avec `delta` positif ou `null` | Session `UNKNOWN`, `session_energy_kwh = null`, aucun crédit. |
| S1 non corroboré | `UNKNOWN`, hors des deux cumuls et hors bonus. |
| Session S1 confirmée ensuite par S2 | Absorbée par la session S2 ; `SMART` crédite l'excédent, `BOOST` ne crédite rien. |
| Quota bas, 429, `KT-CT-1199` | Collecte sautée, retentée au créneau suivant. |
| Six `force_update` en 10 min | Aucune collecte supplémentaire. |
| Plusieurs appareils | S2 par appareil ; S1 désactivée. |
| Appareil réenregistré (nouvel `id`) | Nouvelles entités, cumuls à zéro. |
| Redémarrage de HA pendant un dispatch | Le capteur est `unavailable` jusqu'à la première réponse S3 exploitable, puis reprend. Les automatisations HA recalent leur tarif au démarrage. |
| Fenêtre annoncée, véhicule non branché | Capteur `on`, la Lektrico ne débite rien. En mode A, la maison passerait à tort en HC : écart à mesurer au lot 5. |

## 6. Critères d'acceptation

Lot 1 :

1. `QUERY_FLEX_PLANNED_DISPATCHES` contient `type` et `energyAddedKwh` ; chaque entrée de `dispatches_json` porte `type` et `energy_added_kwh` en plus des cinq clés actuelles.
2. Fenêtre `SMART` 13:00–14:00 UTC issue d'une réponse exploitable, `currentState = SMART_CONTROL_CAPABLE` : `off` à 12:59:59, `on` à 13:00:00, `off` à 14:00:00.
3. `currentState = SMART_CONTROL_IN_PROGRESS` à 18:00 avec une seule fenêtre `SMART` à 23:00 : `off` et `smart_control_hint = true` à 18:00 ; `on` à 23:00 ; `off` à la fin de la fenêtre alors que le statut n'a pas changé.
4. Dans une fenêtre `SMART` en cours, `currentState = BOOSTING` donne `off` ; `isSuspended = true` donne `off`.
5. Une fenêtre `BOOST` ou `TEST` en cours laisse le capteur à `off`.
6. Une fenêtre en cours absente de la réponse exploitable suivante fait passer le capteur à `off` à cette mise à jour.
7. Une réponse S3 avec `errors`, une réponse sans `data`, une pause quota et un `async_refresh_devices` laissent chacun les fenêtres et `planned_fetched_at` inchangés ; `last_update_success` reste vrai dans les deux premiers cas.
8. Le capteur garde son état 59 min après la dernière réponse exploitable et vaut `unavailable` à 61 min, que les cycles intermédiaires aient échoué, été sautés ou n'aient rafraîchi que les appareils.

Lot 2 :

9. Sur un `Store` vide, un premier import de 3 sessions stocke 3 sessions et n'émet aucun événement. Ensuite, 3 nouvelles sessions émettent 3 événements ; la même réponse rejouée 5 fois n'en émet aucun et ne change aucun cumul.
10. Séquence 6,5 → 6 → 6,5 kWh sur une même session `SMART`, avec rechargement de l'entrée entre chaque étape : cumul final 6,5 ; `overcredited_kwh` vaut 0,5 après la deuxième étape.
11. Session `SMART` de 10 kWh sans dispatch, puis la même avec deux dispatches `SMART` de 4 et 6 kWh, avec rechargement intermédiaire : cumul final 10.
12. S1 `delta = "-7.25"` sans fenêtre S3 corroborante : session `UNKNOWN`, `session_energy_kwh = 7.25`, cumuls inchangés. Avec `delta = "2"` ou `null` : `session_energy_kwh = null`, cumuls inchangés.
13. Session S1 de 7,25 kWh recouverte par une fenêtre S3 `SMART` mémorisée : `SMART`, cumul +7,25. La même sans corroboration puis confirmée `SMART` par S2 : cumul +7,25 une seule fois. Confirmée `BOOST` par S2 : cumul inchangé, `type = BOOST`, `source = charging_sessions`.
14. Session de deux dispatches `SMART` avec un coût de 150 centimes EUR : `cost_minor_units = 150` sur la session, aucun coût sur les dispatches.
15. Une session avec une troncature `DISCONNECTED` a `problems = [{"kind": "truncation", "cause": "DISCONNECTED"}]`.
16. Avec 21 sessions servies en deux pages (20 + 1), les 21 sont stockées et `history_complete = true`. Avec `hasNextPage` encore vrai après 5 pages, `history_complete = false` et la collecte suivante part du dernier curseur.
17. Un dispatch commencé le 31 à 23:30 locale et publié le 1er compte dans `smart_kwh_previous_month`, pas dans `smart_kwh_current_month`.
18. Dispatch `SMART` 21:00–23:00 locale de 10 kWh avec des HC à partir de 22:00 : hors HC = 5,0. Si son `end` devient 22:30 avec 10 kWh, hors HC = 6,67 et le crédit hors HC augmente de 1,67.
19. Cadence, sur 60 min simulées après la collecte de démarrage, sans fenêtre : 2 collectes. Six `force_update` dans cet intervalle n'en ajoutent aucune. Un 429 court rejoué par le transport compte pour une seule collecte.
20. S2 en `KT-CT-1113` : appel S1 dans la même collecte, plus aucun appel S2 ensuite, `history_source = completed_dispatches`. S2 en HTTP 400 non qualifié : appel S1 dans la même collecte, S2 retentée aux deux collectes suivantes, désactivée après la troisième.
21. Un échec réseau pendant une collecte laisse `last_update_success` vrai et les entités du lot 1 à jour.
22. Deux appareils et S2 désactivée : aucun appel S1, `history_source = none`.
23. Avec 2 001 sessions, la plus ancienne est supprimée et les cumuls ne changent pas. L'attribut `sessions` ne dépasse jamais 20 entrées.
24. Le diagnostic sérialisé d'une entrée dont l'appareil a l'identifiant fictif `00000000-dead-beef-0000-000000000000` ne contient cette chaîne nulle part.
25. `ruff check .`, `ruff format --check .`, `pyright`, `pytest`, hassfest et la validation HACS passent, sans modification des tests existants.
26. Chaque test ajouté porte sa fiche : `protects=<ce qu'il protège> ; fails_when=<résultat faux qu'il rejette> ; no_claim=<ce qu'un test vert ne prouve pas, et quelles données simulées remplacent quoi>`.

Home Assistant (vérifiés sur l'instance, après accord de Florian) :

27. Lot 3 : pendant une fenêtre `SMART` hors HC, le tarif du compteur Lektrico est `smart_hors_hc` au plus 1 min après le passage à `on`, et `hors_smart` au plus 1 min après le retour à `off`.
28. Lot 3 : sur une journée, la somme des variations journalières des trois index du compteur Lektrico, calculées en tenant compte de la remise à zéro de minuit, égale la variation de l'énergie Lektrico à 0,01 kWh près.
29. Lot 3 : aucune automatisation, aucun helper et aucun compteur existant n'est modifié (comparaison de la configuration avant et après, hors nouveau fichier de package).
30. Lot 4 mode B : avec 15 kWh pilotés sur le mois dont 10 hors HC, tarifs HP 0,20 €, HC 0,14 €, `p` = 0,08 €, le bonus estimé vaut 1,50 €. Un boost de 20 kWh le même mois ne le change pas. Les `select.reseau_octopus*` gardent la valeur dictée par le planning pendant tout le test.
31. Lot 4 mode B : si l'un des deux volumes du mois est `null`, le bonus estimé et le coût net sont `unavailable`.
32. Lot 4 mode A (si retenu) : en plein dispatch hors HC, les sélecteurs valent HC ; une écriture HP par une autre automatisation est corrigée en moins de 5 s ; la désactivation de `input_boolean.octopus_smart_charge_garde` remet les sélecteurs en HP en moins de 5 s, sans attendre la fin du dispatch ; un redémarrage de HA en plein dispatch rétablit HC.
33. Lot 5 : pour un mois M, le rapport donne, face au relevé de M, l'écart sur les kWh pilotés et sur le bonus. Cible : `|estimé − relevé| / relevé ≤ 2 %` pour chacun. Si le relevé indique 0, la cible est un estimé inférieur à 0,5 kWh et à 0,05 €.

## 7. Plan de test

| Niveau | Quoi | Nombre |
|---|---|---|
| Unitaire | Règle d'état, réponse exploitable, `smart_kwh` à un niveau, crédit monotone, qualification S1, absorption S1 par S2, prorata hors HC (minuit, changement d'heure, fin modifiée), totaux par mois de charge, purge | +20 |
| Intégration (pytest HA, API mockée) | Cycle du coordinateur, isolation des erreurs S3 par appareil, cadence au temps écoulé, pagination, replis, rechargement, événements, diagnostics masqués | +12 |
| Fixtures | `flex_planned_dispatches.json`, `charging_sessions_page1.json`, `charging_sessions_page2.json`, `completed_dispatches.json`, construites à partir du schéma public, identifiants fictifs | +4 |
| Manuel sur HA | Critères 27 à 33 | 1 dispatch hors HC, 1 en HC, 1 mois de relevé |

Ce que les tests automatiques ne prouvent pas : que S1 et S2 sont activés sur le compte, que la forme réelle des réponses correspond à la doc, l'ordre de pagination, la profondeur d'historique. Seule une validation réelle y répond (lot 0).

## 8. Écart de précision attendu

| Grandeur | Aujourd'hui | Après | Limite restante |
|---|---|---|---|
| kWh de recharge pilotée par mois | inconnus | donnés par l'API, par mois de charge (lot 2) | Mesure côté véhicule ou côté Octopus, à constater. Hypothèse : c'est la mesure qui sert au bonus. Cible du lot 5 : écart ≤ 2 % avec le relevé. Dispatch non confirmé `SMART` exclu. |
| kWh mesurés à la borne pendant les fenêtres | inconnus | compteur Lektrico par tarif (lot 3) | Côté réseau, pertes incluses : attendu 5 à 10 % au-dessus de l'énergie véhicule, à mesurer sur 5 sessions. Ne voit pas les dispatches non annoncés. |
| Début et fin d'une fenêtre annoncée | inconnus | à la minute | Arrêt anticipé vu avec 0 à 5 min de retard ; à 7,4 kW (hypothèse à relever), 5 min = 0,62 kWh mal classés à la borne. |
| Bonus et coût net mensuels (mode B) | bonus ignoré : coût surestimé du montant du bonus | bonus estimé, coût brut et coût net séparés | Cible : écart ≤ 2 % avec le bonus du relevé du même mois. Objectif à vérifier au lot 5, pas une mesure. Prorata HP/HC à puissance constante pour les intervalles à cheval. |
| Cumuls `total_increasing` | sans objet | comptés à la publication | Glissement possible d'un jour ou d'un mois : ne pas les utiliser pour le rapprochement. Surcrédit résiduel visible dans `overcredited_kwh`. |

La courbe de charge Linky n'est pas retenue comme source : J+1, pas de 30 min, pas de distinction entre la voiture et le logement. Elle sert de contrôle global au lot 5.

## 9. Découpage en lots

| Lot | Contenu | Dépend de | Effort | Risque |
|---|---|---|---|---|
| 0 | Validation réelle en lecture seule : soit une sonde manuelle (accord Q2), soit l'observation du lot 2 après déploiement (accord de déploiement). Constate activation de S1/S2, forme des réponses, ordre de pagination, profondeur observée. | accord de Florian | 1 h | nul (lecture) |
| 1 | S3 enrichi et exploitable, mémoire des fenêtres, capteur binaire, traductions, tests | aucun | 1 j : 3 h coordinateur, 2 h entité, 3 h tests | faible |
| 2 | Historique S2/S1, `Store`, crédit par clé, trois capteurs, événement, diagnostics masqués, doc, tests | 1 (fenêtres S3 persistées) | 2,5 j : 4 h client et pagination, 6 h modèle et crédit, 2 h entités, 1 h diagnostics, 7 h tests | moyen (API non testée) |
| 3 | Inventaire HA, compteur Lektrico par tarif | 1 déployé, accord de Florian | 0,5 j | faible (ajouts seulement) |
| 4 | Mode B : bonus estimé et coût net. Mode A : garde, seulement si Q1 la confirme. | 2 validé (lot 0), Q1, Q5, accord de Florian | 0,5 j | moyen |
| 5 | Rapprochement avec le relevé d'un mois complet | 4, un mois de relevé | 1 h | nul |

```
Lot 1 ──> Lot 2 ──> Lot 0 (validation réelle) ──> Lot 4 ──> Lot 5
   └────> Lot 3
```

**Branche unique sans accord Q2.** Le lot 2 est codé et relu sur les fixtures du schéma public, puis fusionné dans le fork. Il n'est ni déployé sur le HA de Florian ni déclaré validé tant que Florian n'a pas donné soit l'accord Q2 (sonde), soit un accord de déploiement. Aucune sonde et aucune intervention sur HA n'a lieu sans accord explicite. La profondeur d'historique constatée est une valeur observée : une réponse vide ne prouve rien, et rien n'est garanti au-delà de ce qui a été vu.

Le lot 1 passe en premier parce qu'il ne dépend d'aucune inconnue. Le lot 4 passe après la validation réelle parce qu'il affiche un montant en euros. Une PR par lot d'intégration, vers `main` du fork.

## 10. Retour arrière

- Lots 1 et 2 : revenir à la version précédente de l'intégration. Les nouvelles entités deviennent orphelines et se suppriment depuis l'interface ; le fichier `Store` reste sans effet et peut être supprimé de `.storage/`. Aucune entité existante n'est renommée.
- Lot 3 : supprimer le fichier de package et redémarrer HA.
- Lot 4 mode B : supprimer les capteurs ajoutés ; le coût brut existant n'a jamais été modifié.
- Lot 4 mode A : désactiver `input_boolean.octopus_smart_charge_garde`, vérifier que les sélecteurs sont revenus au tarif du planning, puis seulement retirer l'automatisation. Les kWh rangés en HC pendant l'essai ne sont pas reclassés.

## 11. Fichiers concernés

| Fichier | Changement |
|---|---|
| `custom_components/octopus_french/api/intelligent.py` | S3 enrichi et exception sur réponse inexploitable ; requêtes S2 paginée et S1 |
| `custom_components/octopus_french/coordinator_intelligent.py` | Fenêtres par appareil et `planned_fetched_at`, cadence au temps écoulé, replis, événement |
| `custom_components/octopus_french/dispatch_store.py` (nouveau) | Modèle de session, `smart_kwh`, crédit par clé, absorption S1, prorata hors HC, totaux par mois, purge |
| `custom_components/octopus_french/binary_sensor.py` | `OctopusIntelligentDispatchActiveBinarySensor` |
| `custom_components/octopus_french/sensor.py` | Trois capteurs ; attributs supplémentaires du capteur planifié |
| `custom_components/octopus_french/const.py` | Constantes de cadence, de rétention, nom de l'événement |
| `custom_components/octopus_french/__init__.py` | Chargement du `Store`, suppression avec l'entrée |
| `custom_components/octopus_french/diagnostics.py` | Résumé de l'historique, masquage des identifiants d'appareil |
| `custom_components/octopus_french/strings.json`, `translations/*.json` | Noms des quatre entités |
| `tests/test_dispatch_active.py`, `tests/test_dispatch_history.py`, `tests/test_dispatch_store.py` (nouveaux), `tests/test_api_intelligent.py`, test de diagnostics | Tests du plan |
| `tests/fixtures/*.json` | Quatre fixtures |
| `README.md`, `CHANGELOG.md`, `manifest.json` | Documentation et version |

## 12. Règles pour l'agent qui implémente

1. Les critères d'acceptation sont la fiche `protects / fails_when / no_claim` de chaque test, jamais « faire passer les tests ».
2. Code et tests arrivent dans le même changement ; pas de test reporté ni d'assertion vide.
3. Toute modification d'un test existant, d'un seuil, d'un délai ou d'une suppression d'avertissement est signalée sur sa propre ligne dans le compte rendu, avec sa justification.
4. Une commande citée est accompagnée de son résultat observé ; une commande non lancée n'est pas citée.
5. Aucun identifiant, jeton, numéro de compte, PRM ou `device_id` réel dans le dépôt, fixtures comprises.
6. Aucun appel à l'API avec le compte de Florian et aucune intervention sur son HA sans accord explicite relayé par le lead.

## 13. Hors périmètre

- Statistiques HA antidatées à l'heure réelle de la charge.
- Estimation des kWh par l'intégration quand l'API n'en donne pas.
- Détection en temps réel d'un dispatch non annoncé.
- Sessions publiques (`PublicChargingSession`) et recharge hors domicile.
- Pilotage de la borne ou du véhicule ; tableau de bord Lovelace.
- Toute modification des automatisations existantes, dont celles de Grok.
- Suivi du solde et de l'utilisation de la cagnotte.

## 14. Questions ouvertes pour Florian

1. **Q1, facturation pendant un dispatch.** Le contrat « Août 26 » applique-t-il un bonus mensuel sur les seuls kWh de recharge pilotée (mode B, hypothèse retenue d'après la FAQ) ou un tarif creux pour toute la maison pendant le dispatch (mode A) ? Recommandation : confirmer sur les conditions particulières ou le premier relevé ; les lots 1 à 3 avancent sans attendre.
2. **Q2, sonde API.** Accord pour une sonde en lecture seule avec le compte (trois requêtes de lecture, aucune mutation, réponses anonymisées avant tout enregistrement) ? Recommandation : oui. Sans accord, le lot 2 est préparé sur fixtures et attend un accord de déploiement pour sa validation réelle.
3. **Q3, mode A seulement.** Si le mode A est confirmé, la garde est ajoutée à côté de l'existant, sans toucher aux automatisations de Grok. Florian confirme-t-il ce choix ? Recommandation : oui.
4. **Q4, amont.** Les lots 1 et 2 restent-ils dans le fork ou sont-ils proposés à `domodom30/ha-octopus-french` ? Recommandation : fork d'abord.
5. **Q5, prix cible.** Quel est le prix du kWh de recharge pilotée sur ce contrat (0,08 € TTC d'après la FAQ) ? Nécessaire au lot 4.
6. **Q6, borne.** La Lektrico expose-t-elle un capteur d'énergie cumulée fiable, à quelle cadence, et quelle est la puissance de charge habituelle ? À confirmer par l'inventaire du lot 3.
7. **Q7, version en prod.** HA charge la 4.3.1 alors que le fork est en 4.4.0 : met-on à jour avant le lot 1 ? Recommandation : oui, pour isoler les effets.

## 15. Liens

- Doc publique Kraken FR : `https://docs.oefr-kraken.energy/graphql/reference/queries/`, `…/objects/`, `…/interfaces/`, `…/enums/`, `…/unions/`, `…/guides/basics/`
- FAQ Intelligent Octopus : `https://octopusenergy.fr/faq-intelligent-octopus`
- Dépôt amont : `https://github.com/domodom30/ha-octopus-french`

## 16. Réponses à la revue 2/2

Tous les points sont intégrés ; aucun n'est écarté. Deux réserves sont notées.

| Point | Traitement | Où |
|---|---|---|
| B1 statut seul ≠ tarif | Le statut devient un simple indice (`smart_control_hint`). `on` exige une fenêtre `SMART` couvrant l'instant ; boost et suspension priment ; `TEST` exclu. Le dispatch non annoncé n'est plus détecté en temps réel, il est rattrapé par l'historique. | §4.2, §5, CA 3 à 5 |
| B2 import S1 indéterminé | `delta` conservé signé, session `UNKNOWN` sans crédit ; requalification `SMART` seulement par une fenêtre S3 mémorisée ou par S2 ; S2 prime et remplace `type` et `source`. | §4.3, CA 12 et 13 |
| B3 crédit monotone par clé | Unité de crédit = session, énergie calculée à un seul niveau, montant crédité persisté par clé et par cumul, écart résiduel dans `overcredited_kwh`. | §4.3, CA 10 et 11 |
| B4 contrôle sur facture | Mode B pris comme hypothèse, mode A conditionnel ; bonus et kWh comparés au relevé du même mois ; coût brut et net séparés ; base du seuil de 2 % et cas zéro précisés ; exemple à 1,50 €. | §3, §4.4, CA 30 à 33 |
| C1 données absentes | Réponse S3 « exploitable » définie, `planned_fetched_at` par appareil, indisponibilité à 60 min. | §4.2, CA 7 et 8 |
| C2 sélection S2 | Requête écrite avec fragments, `problems`, `Energy`, `Money` ; coût au niveau session. | §4.3, CA 14 et 15 |
| C3 pagination | `pageInfo`, 5 pages par collecte, `history_complete`, totaux par mois de charge. | §4.3, CA 16 et 17 |
| C4 repli sans Lektrico | Le bonus repose sur les totaux du lot 2 ; « estimation indisponible » si un volume manque ; compteur Lektrico journalier, CA sur les variations. | §4.4, CA 28, 30, 31 |
| C5 plafond et repli | Cadence au temps écoulé, définition de la collecte, traitement du 400 non qualifié. | §4.3, CA 19 et 20 |
| C6 diagnostics | Résumé seul, masquage étendu, test avec identifiant fictif. | §4.3, CA 24 |
| C7 Q2 | Branche unique : lot 2 sur fixtures, validation réelle sous accord ; profondeur observée. | §9 |
| C8 retour arrière mode A | Booléen d'activation, réconciliation au démarrage, rétablissement explicite. | §4.4, §10, CA 32 |
| Mineurs | Préconditions des événements ; CI alignée sur `validate.yaml`. | CA 9, CA 25 |

Réserves :

- **FAQ (B4).** Je n'ai pas pu relire la page moi-même. Le mode B reste une hypothèse jusqu'à la réponse à Q1.
- **Sous-champs `Energy` et `Money` (C2).** Repris de la revue, non relus par moi. Si l'API les refuse, le traitement `KT-CT-1113` s'applique et la validation réelle du lot 0 tranche.
