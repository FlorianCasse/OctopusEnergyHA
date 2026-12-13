# Spec : collecte et suivi de la smart-charge Octopus (Intelligent Octopus)

- Tâche : `octopus-smart-charge` · Branche : `florian/octopus-smart-charge` · Date : 2026-12-13
- Périmètre : intégration `custom_components/octopus_french` (lots 0 à 2) et configuration Home Assistant (lots 3 à 5, plan uniquement).
- Statut : spec, aucun code. Rien n'a été appelé avec les identifiants de Florian, rien n'a été lu ni modifié dans Home Assistant.

## 1. Contexte

Florian est passé sur le contrat « Intelligent Octopus Fixe - Août 26 » le 07/12/2026, avec une Tesla Model Y pilotée par Octopus (`smart_control` actif, état `SMART_CONTROL_CAPABLE`). Octopus peut lancer une recharge (« dispatch ») à n'importe quelle heure, y compris hors heures creuses.

Deux manques aujourd'hui :

1. **Collecte.** L'intégration ne remonte que les dispatches à venir. Une fois terminé, un dispatch disparaît : pas d'historique, pas de kWh, pas d'état « dispatch en cours ».
2. **Coût.** Le suivi de coût côté HA applique le planning HC fixe. Une smart-charge hors HC est comptée en heures pleines, donc le coût affiché est surestimé, et le volume chargé sous dispatch est inconnu.

Résultat attendu : savoir à tout instant si un dispatch est en cours, garder l'historique des dispatches avec leurs kWh, et corriger le calcul de coût HA.

## 2. État actuel vérifié

### 2.1 Intégration (code lu sur `florian/octopus-smart-charge`, commit `9ea1806`)

| Élément | Constat | Référence |
|---|---|---|
| Version | `manifest.json` annonce **4.4.0** ; le brief indique 4.3.1 chargée dans HA. La prod HA a donc une version de retard sur cette branche. | `custom_components/octopus_french/manifest.json` |
| Requête dispatches | `flexPlannedDispatches(deviceId)` ne demande que `start` et `end`. | `api/intelligent.py` (`QUERY_FLEX_PLANNED_DISPATCHES`) |
| Dispatches terminés | Aucune requête. Les mots `completedDispatches` et `chargingSessions` n'apparaissent nulle part dans le dépôt. | recherche sur `custom_components/` |
| Coordinateur | Rafraîchit toutes les 5 min : `devices`, `vehicleChargingPreferences`, puis un `flexPlannedDispatches` par appareil. Une erreur sur l'une des requêtes fait échouer tout le cycle. | `coordinator_intelligent.py` (`_async_update_data`), `const.py` (`INTELLIGENT_SCAN_INTERVAL = 5`) |
| Capteur fenêtres | `sensor.<véhicule>_charging_windows` (unique_id `octopus_french_<device_id>_planned_dispatches`) : texte « N programmée(s) » et attributs `dispatches_json`, `next_dispatch`. | `sensor.py` (`OctopusIntelligentPlannedDispatchesSensor`) |
| Capteur binaire | Un seul : `hc_active` par PRM, recalculé chaque minute à partir du planning HC. Aucun capteur binaire lié aux dispatches. | `binary_sensor.py` (`OctopusFrenchHcBinarySensor`) |
| État de charge | `is_device_active()` vaut vrai si `currentState` ∈ {`BOOSTING`, `SMART_CONTROL_IN_PROGRESS`, `TEST_CHARGE_IN_PROGRESS`} ; utilisé par les interrupteurs, pas exposé en capteur binaire. | `coordinator_intelligent.py` |
| Quota API | `async_should_skip_cycle()` lit `rateLimitInfo` au plus tous les 6 cycles, met le polling en pause sous 10 % du budget, sur HTTP 429 ou sur l'erreur `KT-CT-1199`. | `octopus_french.py` |
| Persistance | Aucun usage de `homeassistant.helpers.storage.Store` dans l'intégration. | recherche `Store(` |
| Tests | 24 fichiers `tests/test_*.py`, dont `test_api_intelligent.py` (client mocké par `AsyncMock`) et `test_rate_limit.py`. | `tests/` |

### 2.2 API GraphQL Kraken FR (doc publique, lue le 2026-12-13)

Source : `https://docs.oefr-kraken.energy/graphql/reference/` (pages `queries`, `objects`, `interfaces`, `enums`) et `…/graphql/guides/basics/`. La doc avertit que les champs protégés peuvent ne pas y figurer. **Aucun de ces champs n'a été testé sur le compte de Florian** : leur présence dans le schéma ne prouve pas qu'ils sont activés (erreur possible `KT-CT-1113: Disabled GraphQL field requested`).

| Source | Signature | Champs | Limites documentées |
|---|---|---|---|
| **S1** `completedDispatches` | `completedDispatches(accountNumber: String!): [UpsideDispatchType]` | `start: DateTime!`, `end: DateTime!`, `delta: Decimal` (« Energy in kWh (import has a negative value) »), `meta { location, source }` ; `startDt`, `endDt`, `deltaKwh` dépréciés (retrait à partir du 2027-02-01) | Description : « All completed device dispatches 12 hours behind, in reverse time order. » Par compte, pas par appareil. Erreurs `KT-CT-1111`, `KT-CT-4341`, `KT-CT-1113`. Pas de dépréciation sur la requête. |
| **S2** `chargingSessions` | Champ de `SmartFlexVehicle` et `SmartFlexChargePoint` (interface `ElectricDevice`), atteint par `devices(accountNumber) { ... on SmartFlexVehicle { chargingSessions(first, last, after: DateTime, before: DateTime, sessionTypes: [ChargingSessionType]) } }` | Nœud `SmartFlexChargingSession` : `start`, `end`, `energyAdded: Energy`, `cost: Money`, `stateOfChargeChange`, `stateOfChargeFinal`, `type: SmartFlexChargingType!` (`SMART`, `BOOST`, `TEST`), `targetType`, `dispatches: [SmartFlexDispatch]`, `problems` (erreur ou troncature, avec cause : `DISCONNECTED`, `SUSPENDED`, `BOOST_CHARGING`…) | Pagination obligatoire, `first` < 100. Fenêtre d'historique non documentée. Sous-champs de `Energy` et `Money` non trouvés dans la doc publique. |
| **S3** `flexPlannedDispatches` (déjà utilisée) | `flexPlannedDispatches(deviceId: String!): [SmartFlexDispatch]` | `start`, `end`, `type: SmartFlexChargingType!`, `energyAddedKwh: Decimal` | Erreurs `KT-CT-1111`, `KT-CT-4340`, `KT-CT-1113`. |

Autres faits utiles :

- `plannedDispatches` (par compte) est déprécié au profit de `flexPlannedDispatches` : ne pas l'utiliser.
- `status.current` est déprécié depuis le 2026-11-17 (retrait à partir du 2027-05-17) au profit de `currentState`. L'intégration demande déjà les deux.
- Authentification : jeton JWT Kraken, le même que pour les requêtes existantes (`execute_with_auth`).
- Quotas : complexité max 200 par requête (`KT-CT-1188`), 10 000 nœuds par requête (`KT-CT-1189`), 50 000 points par heure pour un utilisateur, limites par champ (`KT-CT-1199`).

### 2.3 Home Assistant (non vérifié)

Le serveur MCP Home Assistant n'a pas répondu pendant cette session, et la consigne interdit de toucher la prod. Les entités ci-dessous viennent du brief et sont **à confirmer par un inventaire en lecture seule au lot 3** :

- `select.reseau_octopus*` : sélecteurs de tarif des `utility_meter`.
- `schedule.heures_creuses_octopus` : planning HC fixe.
- `input_number` de tarifs et `sensor.octopus_cout_energie_*`.
- Une ou plusieurs automatisations (dont celles de Grok) qui basculent les sélecteurs selon le planning.
- Borne Lektrico et compteur Linky comme sources de kWh.

## 3. Cause de la surestimation

Le sélecteur de tarif des `utility_meter` suit uniquement `schedule.heures_creuses_octopus`. Pendant un dispatch hors HC, l'énergie est rangée dans le compteur HP et valorisée au tarif HP.

Surestimation = `kWh chargés sous dispatch hors HC × (tarif HP − tarif appliqué par Octopus)`.

Exemple purement illustratif (les vrais tarifs sont dans les `input_number`, non lus) : 100 kWh par mois hors HC avec 0,07 €/kWh d'écart donnent 7 € par mois de trop.

**Point non tranché qui change le plan HA (question Q1).** Deux modes de facturation sont possibles et je n'ai pas de source qui tranche pour la France :

- **Mode A (toute la maison).** Pendant un dispatch, toute la consommation du logement passe au tarif creux. C'est l'hypothèse du brief.
- **Mode B (véhicule seul).** Seuls les kWh de la recharge intelligente sont facturés au tarif réduit ; le reste du logement reste en HP. Le README de l'intégration parle d'un « tarif réduit (8 cts/kWh) » pour la recharge, ce qui va dans ce sens.

Le plan ci-dessous a un socle commun aux deux modes (lots 1 à 3) et isole la partie qui dépend de Q1 (lot 4).

## 4. Changement proposé

### 4.1 Vue d'ensemble

```
Kraken FR ── S3 planifiés (5 min) ──┐
          ── S2 sessions (30 min) ──┼─> coordinateur Intelligent ──> Store (historique dédupliqué)
          ── S1 terminés (repli) ───┘            │
                                                 ├─> binary_sensor  Smart-charge en cours
                                                 ├─> sensor         Smart-charges terminées
                                                 ├─> sensor         Énergie smart-charge (kWh, cumul)
                                                 ├─> sensor         Énergie smart-charge hors HC (kWh, cumul)
                                                 └─> événement      octopus_french_dispatch_completed
HA (lots 3-4) : binary_sensor + énergie Lektrico ──> utility_meter « recharge » ──> coût corrigé
```

### 4.2 Lot 1 : dispatch en cours (intégration)

**Requête.** `QUERY_FLEX_PLANNED_DISPATCHES` demande en plus `type` et `energyAddedKwh`. Le capteur existant `planned_dispatches` ajoute ces deux valeurs à chaque entrée de `dispatches_json` ; ses clés actuelles ne changent pas.

**Mémoire des fenêtres.** Le coordinateur garde, par appareil, les fenêtres planifiées vues au dernier rafraîchissement réussi. Une fenêtre reste en mémoire jusqu'à son `end`, même si l'API échoue ensuite.

**Entité.** `binary_sensor`, un par appareil Intelligent.

| Propriété | Valeur |
|---|---|
| `unique_id` | `octopus_french_<device_id>_dispatch_active` |
| `translation_key` | `dispatch_active` (fr « Smart-charge en cours », en « Smart charge in progress ») |
| `device_class` | `running` |
| Appareil | celui du véhicule (`identifiers={(DOMAIN, device_id)}`) |
| Recalcul | à chaque mise à jour du coordinateur et chaque minute (`async_track_time_change(second=0)`, comme `hc_active`) |

**Règle d'état.** Soit `now` l'heure UTC, `W` les fenêtres mémorisées de type `SMART` ou `TEST`, `state` le `currentState` de l'appareil.

1. `on` si `state == SMART_CONTROL_IN_PROGRESS`.
2. Sinon `on` si une fenêtre de `W` vérifie `start <= now < end`, qu'elle figurait dans la dernière réponse réussie de S3 et que `state` n'est pas dans {`SMART_CONTROL_OFF`, `SMART_CONTROL_NOT_AVAILABLE`, `LOST_CONNECTION`, `RETIRED`}.
3. Sinon `off`.

Conséquences voulues : une fenêtre retirée ou raccourcie par l'API cesse de compter au rafraîchissement suivant (dispatch annulé ou interrompu) ; un dispatch lancé sans avoir été planifié est vu par la règle 1 avec au plus 5 min de retard ; un boost (`BOOSTING` ou fenêtre `BOOST`) ne rend jamais le capteur `on`, car un boost n'est pas une recharge pilotée.

**Disponibilité.** `unavailable` si le dernier rafraîchissement réussi du coordinateur date de plus de 60 min. Les consommateurs côté HA doivent traiter `unavailable` comme `off` : en cas de doute on retombe sur le comportement actuel (surestimation), jamais sur une sous-estimation.

**Attributs.** `current_start`, `current_end` (ISO 8601 UTC, `null` hors fenêtre), `source` (`planned`, `device_state` ou `null`), `next_start`, `data_age_seconds`.

### 4.3 Lot 2 : historique des dispatches terminés (intégration)

**Source et repli.** Au premier cycle après démarrage puis au plus une fois toutes les 30 min (un cycle sur six), plus une fois au premier cycle qui suit la fin d'une fenêtre mémorisée :

1. Essayer **S2** avec `first: 20`, `after = maintenant − 7 jours`, `sessionTypes: [SMART, BOOST]`, en demandant pour chaque session `start end type stateOfChargeChange stateOfChargeFinal dispatches { start end type energyAddedKwh }` et, si le lot 0 a confirmé leurs sous-champs, `energyAdded` et `cost`.
2. Si S2 répond `KT-CT-1113`, une erreur de schéma, ou `KT-CT-1188` : mémoriser « S2 indisponible » jusqu'au prochain redémarrage et utiliser **S1**. S1 étant par compte, il n'est utilisé que si le compte a exactement un appareil ; sinon l'historique est indisponible et l'attribut `history_source` vaut `none`.
3. Un échec de S1 ou S2 (réseau, quota, erreur GraphQL) ne fait **pas** échouer le cycle : les données planifiées et l'état de l'appareil restent publiés, et la collecte est retentée au créneau suivant, sans nouvelle tentative dans le même cycle.

**Normalisation.** Chaque dispatch terminé devient un enregistrement :

```json
{
  "device_id": "<uuid>",
  "start": "2026-12-12T13:00:00+00:00",
  "end": "2026-12-12T14:30:00+00:00",
  "type": "SMART",
  "energy_kwh": 9.84,
  "energy_outside_hc_kwh": 9.84,
  "cost": null,
  "source": "charging_sessions",
  "problems": [],
  "first_seen": "2026-12-12T14:35:02+00:00"
}
```

- Avec S2, un enregistrement par élément de `dispatches` ; `energy_kwh = energyAddedKwh`. Si une session n'a aucun dispatch, un seul enregistrement couvrant la session, avec `energy_kwh = energyAdded` si connu.
- Avec S1, `energy_kwh = abs(delta)` (l'import est négatif), `type = SMART`, `source = completed_dispatches`.
- `energy_kwh` vaut `null` quand l'API ne donne rien ; il n'est jamais estimé par l'intégration.
- Les dates sont converties en UTC ; une date sans fuseau est lue comme UTC.
- Un enregistrement dont `end` est dans le futur est ignoré (dispatch pas encore terminé).

**Déduplication.** Clé = (`device_id`, `start` en UTC arrondi à la seconde). Si la clé existe déjà, les champs `end`, `energy_kwh`, `cost`, `problems` sont remplacés par la dernière valeur de l'API et `first_seen` est conservé. Le cumul d'énergie est corrigé de la différence, sans jamais décroître : une correction négative est ignorée pour le cumul et journalisée en `warning`.

**Persistance.** `Store(hass, 1, "octopus_french.dispatches.<entry_id>")`. Contenu : la liste des enregistrements et les deux cumuls par appareil. Le drapeau « S2 indisponible » n'est pas persisté. Rétention : 400 jours et 2 000 enregistrements au plus, les plus anciens sont supprimés en premier. Le fichier est supprimé avec l'entrée de configuration. Les cumuls ne sont jamais recalculés à partir de la liste, pour survivre à la purge.

**Énergie hors HC.** `energy_outside_hc_kwh` répartit `energy_kwh` au prorata de la durée du dispatch située hors des plages HC du PRM (`resolve_hc_schedule`, heure locale `Europe/Paris`). Il est calculé seulement si le compte a exactement un PRM électricité avec un planning HC ; sinon `null` et le capteur associé n'est pas créé. Le prorata suppose une puissance constante : c'est une approximation, signalée dans la documentation.

**Entités**, une série par appareil :

| Entité | `unique_id` | État | Détails |
|---|---|---|---|
| Smart-charges terminées | `…_<device_id>_completed_dispatches` | date de fin du dernier dispatch (`device_class: timestamp`), `unknown` si aucun | Catégorie diagnostic. Attributs : `count_7d`, `energy_7d_kwh`, `history_source`, `last_refresh`, `dispatches` (les 20 derniers enregistrements, pour rester sous la limite de 16 Ko des attributs) |
| Énergie smart-charge | `…_<device_id>_smart_charge_energy` | cumul en kWh des enregistrements `SMART` | `device_class: energy`, `state_class: total_increasing`, 2 décimales |
| Énergie smart-charge hors HC | `…_<device_id>_smart_charge_energy_outside_hc` | cumul en kWh de `energy_outside_hc_kwh` | mêmes classes ; créé seulement si le calcul est possible |

Les cumuls sont restaurés depuis le `Store` au démarrage. Ils augmentent au moment où l'API publie le dispatch, pas au moment de la charge : un dispatch fini à 23 h 50 et publié à 00 h 10 est compté sur le jour suivant dans les statistiques HA. Limite acceptée pour cette version (voir « Hors périmètre »).

**Événement.** `octopus_french_dispatch_completed`, émis une seule fois par nouvelle clé, avec l'enregistrement complet comme données. Une mise à jour d'un enregistrement existant n'émet rien. Au premier démarrage avec un `Store` vide, l'historique récupéré est stocké sans émettre d'événement.

**Diagnostics.** `diagnostics.py` ajoute le nombre d'enregistrements, `history_source` et la date du dernier rafraîchissement ; les `device_id` restent masqués comme aujourd'hui.

**Documentation.** README (tableau des entités du véhicule, section « Recharge Intelligente ») et CHANGELOG, en français, dans le style existant. Traductions dans `strings.json` et `translations/*.json`.

### 4.4 Lots 3 et 4 : plan côté Home Assistant (rien n'est appliqué par cette spec)

Principe : tout est ajouté dans un fichier de package séparé, par exemple `packages/octopus_smart_charge.yaml`. Les automatisations, helpers et compteurs existants ne sont ni modifiés ni supprimés au lot 3.

**Lot 3 : mesurer les kWh chargés sous dispatch (commun aux modes A et B).**

1. Inventaire en lecture seule : identifiants exacts des sélecteurs, du planning, des tarifs, des capteurs de coût, du capteur d'énergie cumulée de la Lektrico (kWh, `total_increasing`) et des automatisations qui écrivent dans `select.reseau_octopus*`.
2. Capteur binaire modèle `binary_sensor.octopus_smart_charge_hors_hc` : `on` si le capteur du lot 1 est `on` et `schedule.heures_creuses_octopus` est `off`. `unavailable` est traité comme `off`.
3. Nouveau `utility_meter` mensuel sur l'énergie de la Lektrico, avec trois tarifs : `smart_hors_hc`, `smart_hc`, `hors_smart`.
4. Nouvelle automatisation qui règle le tarif de ce compteur à chaque changement du capteur du lot 1 ou du planning HC, et au démarrage de HA.

Ce lot donne le chiffre demandé par Florian : les kWh chargés sous dispatch, dont la part hors HC, mesurés côté réseau (pertes de charge incluses), sans toucher au calcul de coût en place. Si la Lektrico n'a pas de capteur d'énergie exploitable, la source de repli est `sensor.<véhicule>_smart_charge_energy_outside_hc` du lot 2.

**Lot 4 : corriger le coût (dépend de Q1, touche la prod, donc accord explicite de Florian avant application).**

- **Mode A.** Nouvelle automatisation « garde » : quand `binary_sensor.octopus_smart_charge_hors_hc` passe à `on`, elle met `select.reseau_octopus*` sur le tarif HC ; quand il repasse à `off`, elle remet le tarif correspondant au planning. Elle se déclenche aussi quand un sélecteur change alors que le capteur est `on`, pour rétablir HC si une automatisation existante vient d'écrire HP. Les automatisations existantes restent intactes ; l'alternative plus propre (une seule automatisation pilotée par « HC ou dispatch ») impose de modifier l'existant, c'est la question Q3.
- **Mode B.** Les `utility_meter` réseau ne changent pas. Un capteur modèle `sensor.octopus_correction_smart_charge` vaut `kWh du tarif smart_hors_hc × (tarif HP − tarif recharge intelligente)` plus, si le tarif de recharge diffère du tarif HC, `kWh du tarif smart_hc × (tarif HC − tarif recharge intelligente)`. Le coût corrigé est `sensor.octopus_cout_energie_*` moins cette correction, exposé dans un nouveau capteur ; l'ancien reste en place pour comparaison. Le tarif de recharge intelligente est un nouvel `input_number`.

**Lot 5 : validation.** Sur un cycle de facturation complet, comparer le coût mensuel HA à la facture Octopus et noter l'écart avant et après correction.

## 5. Cas limites

| Cas | Comportement attendu |
|---|---|
| Dispatch interrompu (câble débranché, suspension, boost) | La fenêtre disparaît ou raccourcit dans S3 : le capteur binaire passe à `off` au rafraîchissement suivant, au plus 5 min après. L'enregistrement terminé porte le `end` réel et la cause dans `problems` quand S2 la donne. |
| Dispatch à cheval sur minuit | Un seul enregistrement, daté en UTC. La répartition par jour est faite par HA sur la source temps réel (Lektrico). Les cumuls du lot 2 comptent le dispatch au moment de sa publication. |
| Changement d'heure | Toutes les comparaisons se font en UTC. Le prorata hors HC découpe le dispatch en segments en heure locale, de sorte qu'un dispatch traversant le changement d'heure utilise le bon planning de chaque côté. |
| Dispatch entièrement hors HC | `energy_outside_hc_kwh = energy_kwh`. |
| Dispatch entièrement en HC | `energy_outside_hc_kwh = 0`. Le capteur binaire est `on`, `binary_sensor.octopus_smart_charge_hors_hc` reste `off`, aucun changement de tarif réseau. |
| Dispatch à cheval sur une limite HC | Prorata à la durée ; côté HA, le tarif du compteur « recharge » change à la minute de la limite. |
| API indisponible | Le capteur binaire continue sur les fenêtres mémorisées jusqu'à leur fin, puis `unavailable` après 60 min sans succès. L'historique n'est pas perdu : il est rattrapé au retour de l'API si celle-ci couvre l'intervalle (fenêtre d'historique à mesurer au lot 0). |
| Panne plus longue que la fenêtre d'historique de l'API | Les dispatches de l'intervalle manquent définitivement dans le `Store`. Les kWh mesurés par la Lektrico pendant ce temps sont classés `hors_smart`. Cas signalé dans le README. |
| Doublons (même dispatch renvoyé à chaque appel, ou par S1 puis S2) | Une seule entrée par clé ; un seul événement ; le cumul n'augmente qu'une fois. |
| Dispatch renvoyé avec des kWh qui évoluent | Mise à jour de l'enregistrement ; le cumul prend la différence positive. |
| Quota API bas, HTTP 429, `KT-CT-1199` | Le mécanisme existant met le polling en pause ; la collecte d'historique saute son créneau, sans nouvelle tentative immédiate. |
| Plusieurs appareils sur le compte | S2 fonctionne par appareil. S1 est désactivé (attribution impossible). |
| Appareil réenregistré (nouvel `id`) | Nouvel appareil HA, nouvelles entités, cumuls repartant de zéro ; les anciens enregistrements restent dans le `Store` jusqu'à leur purge. |
| Redémarrage de HA pendant un dispatch | Au premier rafraîchissement, S3 ou `currentState` rétablissent l'état `on`. L'automatisation HA recale le tarif au démarrage. |
| Fenêtre planifiée mais véhicule non branché | S3 l'annonce, `currentState` reste `SMART_CONTROL_CAPABLE` : le capteur binaire est `on` par la règle 2, mais la Lektrico ne débite rien, donc aucun kWh n'est mal classé. En mode A, la consommation de la maison passerait à tort en HC : écart assumé, à mesurer au lot 5. |
| `energyAddedKwh` ou `delta` absent | `energy_kwh = null`, l'enregistrement est conservé, les cumuls ne bougent pas. |

## 6. Critères d'acceptation

Intégration, lot 1 :

1. `QUERY_FLEX_PLANNED_DISPATCHES` contient `type` et `energyAddedKwh` ; chaque entrée de l'attribut `dispatches_json` porte les clés `type` et `energy_added_kwh` en plus des cinq clés actuelles.
2. Avec une fenêtre `SMART` 13:00–14:00 UTC présente dans la dernière réponse S3 et `currentState = SMART_CONTROL_CAPABLE`, le capteur binaire vaut `off` à 12:59:59, `on` à 13:00:00 et `off` à 14:00:00.
3. Avec `currentState = SMART_CONTROL_IN_PROGRESS` et aucune fenêtre connue, le capteur vaut `on` et `source = device_state`.
4. Une fenêtre en cours absente de la réponse S3 suivante, avec `currentState = SMART_CONTROL_CAPABLE`, fait passer le capteur à `off` dès cette mise à jour.
5. Une fenêtre de type `BOOST` en cours, ou `currentState = BOOSTING`, laisse le capteur à `off`.
6. Après 61 min d'échecs consécutifs du coordinateur, le capteur est `unavailable` ; à 59 min, il garde l'état déduit des fenêtres mémorisées.

Intégration, lot 2 :

7. Une réponse S2 contenant 2 sessions et 3 dispatches produit 3 enregistrements ; la même réponse rejouée 5 fois laisse 3 enregistrements, 3 événements émis au total et un cumul inchangé après le premier passage.
8. Une réponse S2 en erreur `KT-CT-1113` déclenche un appel S1 dans le même cycle, puis plus aucun appel S2 jusqu'au redémarrage ; `history_source = completed_dispatches`.
9. Avec S1, `delta = "-7.25"` donne `energy_kwh = 7.25`.
10. Un échec réseau sur la collecte d'historique laisse `last_update_success` à vrai et les entités du lot 1 à jour.
11. Hors démarrage et hors fin de fenêtre, la collecte d'historique fait au plus 2 appels par heure ; un test compte les appels sur les 12 cycles simulés qui suivent la collecte de démarrage, sans fenêtre planifiée, et en trouve 2.
12. Un dispatch 21:00–23:00 heure locale avec `energy_kwh = 10` et des HC commençant à 22:00 donne `energy_outside_hc_kwh = 5.0`.
13. Après rechargement de l'entrée de configuration, les deux cumuls et la liste des enregistrements sont identiques à leur valeur d'avant.
14. Un enregistrement dont l'énergie passe de 4,0 à 6,5 kWh augmente le cumul de 2,5 ; un passage de 6,5 à 6,0 ne le change pas et écrit un `warning`.
15. Avec 2 001 enregistrements, le plus ancien est supprimé et les cumuls ne changent pas.
16. Avec deux appareils sur le compte et S2 indisponible, aucun appel S1 n'est fait et `history_source = none`.
17. L'attribut `dispatches` ne dépasse jamais 20 entrées.
18. `hassfest`, la validation HACS, `ruff` et la suite `pytest` existante passent sans modification des tests existants.
19. Chaque test ajouté porte sa fiche : `protects=<ce qu'il protège> ; fails_when=<résultat faux qu'il rejette> ; no_claim=<ce qu'un test vert ne prouve pas, et quelles données simulées remplacent quoi>`.

Home Assistant, lots 3 à 5 (vérifiés sur l'instance, après accord de Florian) :

20. Pendant un dispatch hors HC, le tarif actif du compteur « recharge » est `smart_hors_hc` au plus 1 min après le passage à `on` du capteur du lot 1, et revient à `hors_smart` au plus 1 min après son retour à `off`.
21. Sur une journée avec au moins un dispatch, la somme des trois tarifs du compteur « recharge » égale l'énergie Lektrico de la journée à 0,01 kWh près.
22. Mode A : pendant un dispatch hors HC, `select.reseau_octopus*` vaut le tarif HC ; une écriture HP par une automatisation existante est corrigée en moins de 5 s.
23. Aucune automatisation, aucun helper et aucun compteur existant n'a été modifié au lot 3 (comparaison de la configuration avant et après, hors nouveau fichier de package).
24. Lot 5 : l'écart entre le coût mensuel HA corrigé et la facture est noté, avec l'écart avant correction, dans le rapport de lot.

## 7. Plan de test

| Niveau | Quoi | Nombre |
|---|---|---|
| Unitaire | Normalisation S1 et S2, clé de déduplication, prorata hors HC (dont changement d'heure et minuit), règle d'état du capteur binaire, purge du `Store` | +14 |
| Intégration (pytest HA, API mockée) | Cycle du coordinateur avec repli S2 vers S1, isolation des erreurs, cadence des appels, restauration après rechargement, événement unique, création conditionnelle des entités | +9 |
| Fixtures | `flex_planned_dispatches.json`, `charging_sessions.json`, `completed_dispatches.json`, anonymisées, construites à partir du schéma public puis remplacées par les réponses réelles du lot 0 si Florian l'autorise | +3 |
| Manuel sur HA | Critères 20 à 24, sur un dispatch réel | 1 dispatch hors HC, 1 dispatch en HC |

Ce que les tests automatiques ne prouvent pas : que S1 et S2 sont activés sur le compte de Florian, que la forme réelle des réponses correspond à la doc, et la durée réelle d'historique. Seul le lot 0 répond à ces points.

## 8. Écart de précision attendu

| Grandeur | Aujourd'hui | Après | Limite restante |
|---|---|---|---|
| kWh chargés sous dispatch | inconnus | mesurés à la Lektrico (lot 3), et donnés par l'API (lot 2) | Lektrico : précision du compteur de la borne (valeur à relever au lot 3). API : énergie côté véhicule, pertes de charge exclues, soit typiquement 5 à 10 % de moins que le réseau ; à mesurer en comparant les deux sur 5 dispatches. |
| Début et fin d'un dispatch planifié | inconnus | à la minute | aucune au-delà de la minute |
| Début d'un dispatch non planifié, ou arrêt anticipé | inconnus | détectés avec 0 à 5 min de retard | À 7,4 kW (hypothèse, puissance réelle à relever), 5 min représentent 0,62 kWh mal classés par transition. |
| Coût mensuel | surestimé de `kWh hors HC × écart de tarif` | corrigé | Cible : écart avec la facture inférieur à 2 %. C'est un objectif, pas une mesure ; le lot 5 le vérifie. En mode A, la consommation de la maison pendant une fenêtre planifiée sans charge effective peut être classée HC à tort. |
| Répartition par jour des cumuls API | sans objet | décalée de la latence de publication (jusqu'à 30 min, plus le délai de l'API) | Les totaux mensuels sont justes, les totaux journaliers peuvent glisser d'un jour autour de minuit. |

La courbe de charge Linky n'est pas retenue comme source : elle arrive à J+1 et par pas de 30 min, donc elle ne sépare pas la voiture du reste du logement ni un dispatch plus court qu'un pas. Elle sert seulement de contrôle global au lot 5.

## 9. Découpage en lots

| Lot | Contenu | Dépend de | Effort | Risque |
|---|---|---|---|---|
| 0 | Sonde API en lecture seule sur le compte de Florian : S1, S2 (avec sous-champs `Energy` et `Money`), S3 enrichi ; durée d'historique ; coût en points. Sortie : fixtures anonymisées. | accord Q2 | 1 h | nul (lecture) |
| 1 | S3 enrichi, mémoire des fenêtres, capteur binaire, traductions, tests | aucun | 1 j : 2 h coordinateur, 2 h entité, 3 h tests, 1 h doc | faible |
| 2 | Historique S2/S1, `Store`, trois capteurs, événement, diagnostics, doc, tests | 0 | 1,5 j : 3 h client et normalisation, 3 h `Store` et cumuls, 2 h entités, 4 h tests | moyen (API non testée) |
| 3 | Inventaire HA, package « recharge » sur la Lektrico | 1 déployé dans HA | 0,5 j | faible (ajouts seulement) |
| 4 | Correction du coût, mode A ou B | 3, Q1, accord de Florian | 0,5 j | moyen (touche le coût affiché) |
| 5 | Comparaison avec la facture | 4, un cycle de facturation | 1 h | nul |

```
Lot 1 ───────────────> Lot 3 ──> Lot 4 ──> Lot 5
Lot 0 ──> Lot 2 ─────────┘ (source de repli des kWh)
```

Le lot 1 passe en premier parce qu'il ne dépend d'aucune inconnue (S3 fonctionne déjà) et débloque à lui seul la mesure Lektrico du lot 3. Le lot 2 attend le lot 0 pour ne pas coder contre une API non vérifiée. Le lot 4 passe en dernier parce qu'il est le seul à modifier un chiffre que Florian consulte.

Une PR par lot d'intégration (lots 1 et 2), vers `main` du fork.

## 10. Retour arrière

- Lots 1 et 2 : revenir à la version précédente de l'intégration. Les nouvelles entités deviennent orphelines et se suppriment depuis l'interface ; le fichier `Store` reste sur disque sans effet et peut être supprimé de `.storage/`. Aucune entité existante n'est renommée, aucune migration de registre.
- Lot 3 : supprimer le fichier de package et redémarrer HA.
- Lot 4 : désactiver la nouvelle automatisation (mode A) ou ignorer le nouveau capteur (mode B). Les compteurs réseau gardent les kWh déjà classés ; en mode A, les kWh rangés en HC pendant l'essai ne sont pas reclassés.

## 11. Fichiers concernés

| Fichier | Changement |
|---|---|
| `custom_components/octopus_french/api/intelligent.py` | S3 enrichi ; nouvelles requêtes S2 et S1 ; méthodes `get_charging_sessions`, `get_completed_dispatches` |
| `custom_components/octopus_french/coordinator_intelligent.py` | Mémoire des fenêtres, cadence de collecte, repli, normalisation, déduplication, cumuls, événement |
| `custom_components/octopus_french/dispatch_store.py` (nouveau) | Enveloppe du `Store`, purge, calcul du prorata hors HC |
| `custom_components/octopus_french/binary_sensor.py` | `OctopusIntelligentDispatchActiveBinarySensor` |
| `custom_components/octopus_french/sensor.py` | Trois capteurs ; attributs supplémentaires du capteur planifié |
| `custom_components/octopus_french/const.py` | Constantes de cadence, de rétention et nom de l'événement |
| `custom_components/octopus_french/__init__.py` | Chargement du `Store`, suppression avec l'entrée |
| `custom_components/octopus_french/diagnostics.py` | Résumé de l'historique |
| `custom_components/octopus_french/strings.json`, `translations/*.json` | Noms des quatre entités |
| `tests/test_dispatch_active.py`, `tests/test_dispatch_history.py`, `tests/test_dispatch_store.py` (nouveaux), `tests/test_api_intelligent.py` | Tests du plan |
| `tests/fixtures/*.json` | Trois fixtures |
| `README.md`, `CHANGELOG.md`, `manifest.json` | Documentation et version |

## 12. Règles pour l'agent qui implémente

1. Les critères d'acceptation sont la fiche `protects / fails_when / no_claim` de chaque test, jamais « faire passer les tests ».
2. Code et tests arrivent dans le même changement ; pas de test reporté ni d'assertion vide.
3. Toute modification d'un test existant, d'un seuil, d'un délai ou d'une suppression d'avertissement est signalée sur sa propre ligne dans le compte rendu, avec sa justification.
4. Une commande citée est accompagnée de son résultat observé ; une commande non lancée n'est pas citée.
5. Aucun identifiant, jeton, numéro de compte, PRM ou `device_id` réel dans le dépôt, y compris dans les fixtures.
6. Les lots 3 et 4 ne sont jamais appliqués à l'instance HA sans accord explicite de Florian relayé par le lead.

## 13. Hors périmètre

- Statistiques HA antidatées à l'heure réelle de la charge (import par `statistics_import.py`) : envisageable plus tard si le glissement autour de minuit gêne.
- Estimation des kWh par l'intégration quand l'API n'en donne pas.
- Sessions publiques (`PublicChargingSession`) et recharge hors domicile.
- Pilotage de la borne Lektrico ou du véhicule.
- Tableau de bord Lovelace.
- Modification des automatisations existantes, dont celles de Grok (sauf décision contraire en Q3).
- Refonte du calcul de coût de l'intégration elle-même (`current_rate`, statistiques importées).

## 14. Questions ouvertes pour Florian

1. **Q1, mode de facturation.** Pendant un dispatch hors HC, Octopus facture-t-il au tarif réduit toute la maison (A) ou seulement la recharge du véhicule (B) ? Recommandation : vérifier sur les conditions du contrat ou la première facture Intelligent ; en attendant, livrer les lots 1 à 3, qui servent dans les deux cas. Sans réponse, le lot 4 reste bloqué.
2. **Q2, sonde API.** Accord pour un appel réel en lecture seule avec le compte de Florian (lot 0 : trois requêtes de lecture, aucune mutation, réponses anonymisées avant tout enregistrement) ? Recommandation : oui, car la doc publique ne dit ni si S1 et S2 sont activés en France, ni la durée d'historique, ni la forme de `Energy` et `Money`. Sans accord, le lot 2 est codé contre le schéma public avec le repli prévu, et vérifié seulement en prod.
3. **Q3, automatisation existante.** En mode A, préfère-t-on la « garde » ajoutée à côté (aucune modification de l'existant, mais deux automatisations écrivent le même sélecteur) ou la modification de l'automatisation en place pour qu'elle suive « HC ou dispatch » ? Recommandation : la garde pour commencer, puis fusion une fois le lot 5 concluant.
4. **Q4, amont.** Les lots 1 et 2 restent-ils dans le fork ou sont-ils proposés à `domodom30/ha-octopus-french` ? Recommandation : fork d'abord, proposition amont après un mois d'usage.
5. **Q5, tarif de la recharge intelligente.** Quel est le prix du kWh de recharge intelligente sur ce contrat, et est-il égal au tarif HC ? Nécessaire au mode B.
6. **Q6, borne.** La Lektrico expose-t-elle un capteur d'énergie cumulée fiable dans HA, et quelle est la puissance de charge habituelle ? À confirmer par l'inventaire du lot 3.
7. **Q7, version en prod.** HA charge la 4.3.1 alors que le fork est en 4.4.0 : met-on à jour avant le lot 1, ou le lot 1 embarque-t-il la montée de version ? Recommandation : mettre à jour avant, pour isoler les effets.

## 15. Liens

- Doc publique Kraken FR : `https://docs.oefr-kraken.energy/graphql/reference/queries/`, `…/objects/`, `…/interfaces/`, `…/enums/`, `…/guides/basics/`
- Dépôt amont : `https://github.com/domodom30/ha-octopus-french`
