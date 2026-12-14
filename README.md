# Octopus Energy France pour Home Assistant

[![GitHub Release](https://img.shields.io/github/release/domodom30/ha-octopus-french)](https://github.com/domodom30/ha-octopus-french/releases)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
![installation_badge](https://img.shields.io/badge/dynamic/json?color=41BDF5&logo=home-assistant&label=integration%20usage&suffix=%20installs&cacheSeconds=15600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.octopus_french.total)

Intégration Octopus Energy France (non officiel) pour Home Assistant.

<p align="center">
  <img src="assets/octopus-demo.gif" width="800" alt="Dashboard Home Assistant construit avec les capteurs Octopus Energy France : consommation électrique HP/HC et gaz jour par jour, avec les coûts">
  <br>
  <sub>Exemple de dashboard construit avec les capteurs de l'intégration.</sub>
</p>

⭐ **L'intégration vous sert ? Une étoile sur le dépôt aide d'autres utilisateurs à la trouver.**

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)

---

## 🌟 Fonctionnalités

### 📊 Suivi de la consommation

- **Consommation électrique**
  - Mode BASE : consommation et coût mensuel
  - Mode HPHC : consommation et coût mensuel (heures pleines / heures creuses)
  - **Mode OctoTempo** : consommation et coût mensuel par couleur × période (6 capteurs : Été HP/HC, Hiver HP/HC, Rouge HP/HC)
  - **Statistiques historiques** : Import automatique de l'historique dans le tableau de bord Énergie
  - **Dernier relevé** : Valeur et détails de la dernière lecture quotidienne (avec ventilation Tempo si applicable)
- **Consommation de gaz** : cumulative mensuelle, avec le **dernier relevé** du compteur et l'historique journalier importé dans le tableau de bord Énergie
- **Abonnement** : Coût mensuel de l'abonnement électricité

### 🔢 Index des compteurs Linky

- **Index BASE** : Valeur actuelle du compteur
- **Index HP/HC** : Valeurs actuelles des compteurs heures pleines/creuses
- Suivi de la consommation entre deux relevés
- Fiabilité des données (REAL/ESTIMATED)

### 💰 Suivi financier

- **Solde de la cagnotte** (POT_LEDGER)
- **Dernières factures** avec statut de paiement :
  - Facture électricité (FRA_ELECTRICITY_LEDGER)
  - Facture gaz (FRA_GAS_LEDGER)
- **Statuts détaillés** : Scheduled, Pending, Cleared, Failed, etc.
- **Dates de paiement prévues**

### 🏠 Appareils & Organisation

Appareils séparés pour une organisation claire :

- **Compte Octopus Energy** : solde cagnotte, factures (électricité & gaz)
- **Compteur Linky** (électricité) : consommation, coûts, index, contrat
- **Compteur Gazpar** (gaz) : consommation, contrat

### ⚡ Recharge Intelligente (Octopus Intelligent)

Octopus Energy propose un service « [Intelligent Recharge](https://octopusenergy.fr/intelligent-octopus) » permettant de planifier la recharge d'un véhicule électrique à tarif réduit (8 cts/kWh).

Cette intégration ajoute le support complet de cette fonctionnalité dans Home Assistant :

- **Interrupteur Recharge Rapide** : déclenche ou annule une recharge immédiate hors planning
- **Interrupteur Contrôle Intelligent** : suspend ou rétablit le pilotage automatique Octopus. Suspendre empêche Octopus d'interrompre une session de charge qu'il n'a pas planifiée, sans le coût d'un boost.
- **Capteur État du Dispositif VE** : affiche le statut courant du véhicule (SMART_CONTROL_CAPABLE, BOOSTING, SMART_CONTROL_IN_PROGRESS, etc.).
- **Capteurs** : cible SOC semaine/weekend, heure cible, fenêtres de dispatch planifiées (avec leur type et leur énergie prévue).

> **Contributeur** : [@jeremygovi](https://github.com/jeremygovi) via [PR #31](https://github.com/domodom30/ha-octopus-french/pull/31)

### 🌬️ Fan Club (réduction éolienne locale)

Pour les clients de l'offre **Octopus Fan Club**, un capteur **Réduction Fan Club** affiche la réduction en cours (0 %, 20 % ou 50 %) accordée selon la production du parc éolien local, ainsi que la prévision des prochaines demi-heures. Le capteur n'est créé que si l'offre est active sur le compte.

### ⚙️ Fonctionnalités avancées

- **Mise à jour automatique** toutes les 60 minutes (5 minutes pour les données Intelligent, 15 minutes pour le Fan Club)
- **Service de mise à jour forcée** pour rafraîchir immédiatement
- **Compatible avec le tableau de bord Énergie** de Home Assistant
- **Gestion automatique de l'authentification** : rafraîchissement des tokens, conservés entre les redémarrages
- **Exclusion automatique** des compteurs résiliés

---

## 📥 Installation

### HACS (Recommandé)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=domodom30&repository=ha-octopus-french&category=integration)

1. Ouvrez HACS dans Home Assistant
2. Cliquez sur "Intégrations"
3. Cliquez sur les trois points en haut à droite
4. Sélectionnez "Dépôts personnalisés"
5. Ajoutez l'URL : `https://github.com/domodom30/ha-octopus-french`
6. Sélectionnez la catégorie "Integration"
7. Cliquez sur "Télécharger"
8. Redémarrez Home Assistant

### Installation manuelle

1. Téléchargez la dernière version depuis [GitHub](https://github.com/domodom30/ha-octopus-french/releases)
2. Extrayez le dossier `octopus_french` dans votre répertoire `custom_components`
3. Redémarrez Home Assistant

---

## ⚙️ Configuration

### Configuration initiale

1. Allez dans **Paramètres** → **Appareils et services**
2. Cliquez sur **"+ Ajouter une intégration"**
3. Recherchez **"Octopus Energy France"**
4. Entrez vos identifiants Octopus Energy :
   - **E-mail**
   - **Mot de passe**
5. Cliquez sur **Soumettre**

### Fréquence de rafraîchissement

Les données sont rafraîchies automatiquement toutes les **60 minutes** (5 minutes pour Octopus Intelligent, 15 minutes pour le Fan Club). Le service `octopus_french.force_update` permet un rafraîchissement immédiat.

#### Quota de l'API et blocage 403

- L'intégration s'identifie auprès de l'API avec un `User-Agent` explicite (`ha-octopus-french/<version>`) et une session HTTP dédiée.
- Si l'API répond **HTTP 403** depuis sa couche de protection CloudFront/WAF (« Request blocked »), un ticket **Réparations** « API Octopus Energy bloquée » est créé ; il disparaît au premier rafraîchissement réussi.
- Le budget de points de l'API (`rateLimitInfo`) est relevé périodiquement : quand il est presque épuisé (moins de 10 % restant) ou que l'API bloque le compte, les rafraîchissements sont suspendus jusqu'à la fin du délai annoncé et les dernières données sont conservées. Un `Retry-After` reçu sur une erreur **429** est respecté.

---

## 📋 Entités créées

### 🏢 Appareil Compte (Compte Octopus Energy)

| Entité              | Type    | Classe   | Description                                |
| ------------------- | ------- | -------- | ------------------------------------------ |
| Solde cagnotte      | Capteur | Monetary | Solde de la cagnotte (POT_LEDGER)          |
| Facture électricité | Capteur | Monetary | Montant de la dernière facture électricité |
| Facture gaz         | Capteur | Monetary | Montant de la dernière facture gaz         |
| Réduction Fan Club  | Capteur | %        | Réduction éolienne en cours (offre Fan Club, un capteur par parc) |

**Attributs des factures :**

- `payment_status` : Statut du paiement (scheduled, pending, cleared, failed, etc.)
- `total_amount` : Montant total de la facture
- `customer_amount` : Part client
- `expected_payment_date` : Date de paiement prévue

**Attributs de la réduction Fan Club :**

- `discount_source` : Parc éolien à l'origine de la réduction (ex. `#1 Fan (FRA): Les Touches 2`)
- `current_start` : Début de la demi-heure en cours
- `next_discount` / `next_discount_start` : Prochaine réduction différente prévue et son heure de début
- `forecast` : Prévision des réductions (`valid_time`, `discount` en %)

**Exemple : lancer le chauffe-eau dès que la réduction atteint 20 %**

```yaml
automation:
  - alias: "Chauffe-eau sur réduction Fan Club"
    trigger:
      - platform: numeric_state
        entity_id: sensor.compte_octopus_energy_reduction_fan_club
        above: 19
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.chauffe_eau
```

L'identifiant exact de l'entité dépend du nom de l'appareil compte : le vérifier dans **Paramètres → Entités**.

---

### ⚡ Appareil Compteur Électrique (Linky)

#### Capteurs principaux

**Pour les contrats BASE :**

| Entité       | Type    | Classe   | State Class | Description                              |
| ------------ | ------- | -------- | ----------- | ---------------------------------------- |
| Consommation | Capteur | Energy   | Total       | Consommation BASE (kWh) du mois en cours |
| Coût         | Capteur | Monetary | Total       | Coût BASE (€) du mois en cours           |
| Abonnement   | Capteur | Monetary | Total       | Coût mensuel de l'abonnement             |
| Contrat      | Capteur | -        | -           | Type de contrat et informations          |

**Pour les contrats HPHC (Heures Pleines / Heures Creuses) :**

| Entité          | Type    | Classe   | State Class | Description                       |
| --------------- | ------- | -------- | ----------- | --------------------------------- |
| Consommation HP | Capteur | Energy   | Total       | Consommation heures pleines (kWh) |
| Consommation HC | Capteur | Energy   | Total       | Consommation heures creuses (kWh) |
| Coût HP         | Capteur | Monetary | Total       | Coût heures pleines (€)           |
| Coût HC         | Capteur | Monetary | Total       | Coût heures creuses (€)           |
| Abonnement      | Capteur | Monetary | Total       | Coût mensuel de l'abonnement      |
| Contrat         | Capteur | -        | -           | Type de contrat et informations   |

**Capteur de diagnostic HPHC (désactivé par défaut) :**

| Entité        | Type    | Classe | Description                                                            |
| ------------- | ------- | ------ | ------------------------------------------------------------------------ |
| Tarif en cours| Capteur | -      | €/kWh actif à l'instant (HP ou HC selon l'heure), mis à jour chaque minute |

> À activer dans **Paramètres → Entités** si votre installation n'expose qu'une
> seule entité de consommation réseau combinée (ex. ZLinky TIC) : sélectionnez
> alors ce capteur comme « Entité avec le prix actuel » dans le suivi des coûts
> du tableau de bord Énergie. Si vous disposez de deux entités de consommation
> séparées (heures pleines / heures creuses), préférez plutôt `rate_peak_hours`
> et `rate_off_peak_hours`, chacune associée à sa propre source.

**Pour les contrats OctoTempo :**

| Entité                | Type    | Classe   | State Class | Description                                  |
| --------------------- | ------- | -------- | ----------- | -------------------------------------------- |
| Consommation été HP   | Capteur | Energy   | Total       | Consommation jours Été Heures Pleines (kWh)  |
| Consommation été HC   | Capteur | Energy   | Total       | Consommation jours Été Heures Creuses (kWh)  |
| Consommation hiver HP | Capteur | Energy   | Total       | Consommation jours Hiver Heures Pleines (kWh)|
| Consommation hiver HC | Capteur | Energy   | Total       | Consommation jours Hiver Heures Creuses (kWh)|
| Consommation rouge HP | Capteur | Energy   | Total       | Consommation jours Rouge Heures Pleines (kWh)|
| Consommation rouge HC | Capteur | Energy   | Total       | Consommation jours Rouge Heures Creuses (kWh)|
| Coût été HP           | Capteur | Monetary | Total       | Coût jours Été HP (€)                        |
| Coût été HC           | Capteur | Monetary | Total       | Coût jours Été HC (€)                        |
| Coût hiver HP         | Capteur | Monetary | Total       | Coût jours Hiver HP (€)                      |
| Coût hiver HC         | Capteur | Monetary | Total       | Coût jours Hiver HC (€)                      |
| Coût rouge HP         | Capteur | Monetary | Total       | Coût jours Rouge HP (€)                      |
| Coût rouge HC         | Capteur | Monetary | Total       | Coût jours Rouge HC (€)                      |
| Abonnement            | Capteur | Monetary | Total       | Coût mensuel de l'abonnement                 |
| Contrat               | Capteur | -        | -           | Type de contrat et informations              |

**Capteurs de diagnostic OctoTempo :**

| Entité                   | Type    | Classe | Description                                                                              |
| ------------------------ | ------- | ------ | ---------------------------------------------------------------------------------------- |
| Tarif été HP             | Capteur | -      | Tarif Été Heures Pleines (€/kWh)                                                         |
| Tarif été HC             | Capteur | -      | Tarif Été Heures Creuses (€/kWh)                                                         |
| Tarif hiver HP           | Capteur | -      | Tarif Hiver Heures Pleines (€/kWh)                                                       |
| Tarif hiver HC           | Capteur | -      | Tarif Hiver Heures Creuses (€/kWh)                                                       |
| Tarif rouge HP           | Capteur | -      | Tarif Rouge Heures Pleines (€/kWh)                                                       |
| Tarif rouge HC           | Capteur | -      | Tarif Rouge Heures Creuses (€/kWh)                                                       |
| Couleur Tempo aujourd'hui| Capteur | -      | ROUGE si annoncé ou confirmé par un relevé du jour, ETE / HIVER sinon                   |
| Couleur Tempo demain     | Capteur | -      | ROUGE si annoncé, saison (ETE / HIVER) sinon                                              |
| Tarif Tempo en cours     | Capteur | -      | €/kWh actif à l'instant (couleur du jour × HC/HP), mis à jour chaque minute              |

> **Annonce des jours rouges.** Octopus indique que les jours rouges de son
> [offre OctoSaisons](https://octopusenergy.fr/octosaisons) sont les mêmes que ceux de Tempo.
> L'intégration lit les annonces du jour et du lendemain via l'API publique de
> [Calendrier Tempo](https://www.calendrier-tempo.fr/api-tempo) (CC BY 4.0), sans
> clé ni autre intégration Home Assistant. Seuls la date (Europe/Paris) et le code
> couleur sont utilisés ; les prix et les heures pleines/creuses restent ceux du contrat Octopus.
>
> Une journée tarifaire va de **7 h à 7 h le lendemain (Europe/Paris)**. Avant
> 7 h, « aujourd’hui » désigne la journée commencée la veille et « demain »
> celle qui commence à 7 h.
>
> Sans annonce (avant la publication du lendemain, vers 11 h, ou si Calendrier
> Tempo est injoignable), les capteurs se replient sur la saison : ce repli ne
> confirme pas l'absence d'un jour rouge (`red_day_detectable: false`). Une panne
> durable de Calendrier Tempo est signalée une fois dans les journaux.
> L'attribut `source` indique la provenance de la couleur (`calendrier_tempo`,
> `season`, `measurements` ou `index`), et `reading_date` la date du relevé,
> s'il existe.

---

#### Capteurs dérivés (Diagnostic, désactivés par défaut)

Calculés à partir des données déjà récupérées (aucun appel API supplémentaire) ; à activer dans **Paramètres → Entités**.

| Entité                          | Type    | Classe   | Contrats              | Description                                                                                                  |
| ------------------------------- | ------- | -------- | --------------------- | ------------------------------------------------------------------------------------------------------------ |
| Part des heures creuses (mois)  | Capteur | -        | HPHC, 2 saisons, Tempo| % de la consommation du mois en heures creuses ; attributs `peak_ratio`, `peak_kwh`, `off_peak_kwh`          |
| Coût total mensuel              | Capteur | Monetary | Tous                  | Coût de la consommation du mois + abonnement mensuel (€) ; attributs `consumption_cost`, `subscription_cost` |

#### Capteurs d'index (Diagnostic)

**Pour les contrats BASE :**

| Entité | Type    | Classe | Description                   |
| ------ | ------- | ------ | ----------------------------- |
| Index  | Capteur | Energy | Index actuel du compteur BASE |

**Pour les contrats HPHC :**

| Entité   | Type    | Classe | Description                 |
| -------- | ------- | ------ | --------------------------- |
| Index HP | Capteur | Energy | Index actuel heures pleines |
| Index HC | Capteur | Energy | Index actuel heures creuses |

**Attributs des index :**

- `prm_id` : Identifiant PRM
- `index_start` : Index de départ de la période
- `consumption` : Consommation sur la période
- `period_start` : Début de période de relevé
- `period_end` : Fin de période de relevé
- `index_reliability` : Fiabilité de l'index (REAL/ESTIMATED)

#### Capteur binaire Heures Creuses (HPHC et OctoTempo)

| Entité                  | Type           | Description                                                 |
| ----------------------- | -------------- | ----------------------------------------------------------- |
| HC Active               | Capteur binaire | Indique si l'heure actuelle est en période heures creuses   |

**États :**
- `ON` : Période heures creuses en cours
- `OFF` : Période heures pleines en cours

**Attributs :**
- `hc_source` : Source des horaires (`contract` = timeSlots du contrat, `linky` = label du compteur)
- `hc_type` : Type de période (HC par exemple)
- `total_hc_hours` : Nombre total d'heures creuses par jour
- `hc_schedule_available` : Horaires HC disponibles (true/false)
- `hc_range_X` : Plage horaire X (format `HH:MM - HH:MM`)
- `hc_range_X_duration_h` : Durée de la plage X (heures)

**Exemple d'utilisation :**
```yaml

  # Chauffe-eau allumé pendant les HC, éteint en HP
  # Remplacez switch.chauffe_eau par votre entité

  automation:
    - alias: "Octopus — Chauffe-eau ON en heures creuses"
      description: >
        Allume le chauffe-eau dès que les HC commencent,
        l'éteint dès qu'elles se terminent.
      triggers:
        - trigger: state
          entity_id: binary_sensor.octopus_french_hc_active
          to: "on"
          id: hc_debut
        - trigger: state
          entity_id: binary_sensor.octopus_french_hc_active
          to: "off"
          id: hc_fin
      conditions: []
      actions:
        - choose:
            - conditions:
                - condition: trigger
                  id: hc_debut
              sequence:
                - action: switch.turn_on
                  target:
                    entity_id: switch.chauffe_eau
                - action: notify.mobile_app_votre_telephone
                  data:
                    title: "⚡ Heures Creuses"
                    message: >
                      HC actives jusqu'à {{ state_attr('binary_sensor.octopus_french_hc_active', 'hc_range_1') }}.
                      Total : {{ state_attr('binary_sensor.octopus_french_hc_active', 'total_hc_hours') }} h
            - conditions:
                - conditions:
                  - condition: trigger
                    id: hc_fin
              sequence:
                - action: switch.turn_off
                  target:
                    entity_id: switch.chauffe_eau
```

#### Capteur dernier relevé (Diagnostic)

| Entité         | Type    | Classe | Description                        |
| -------------- | ------- | ------ | ---------------------------------- |
| Dernier relevé | Capteur | Energy | Valeur du dernier relevé quotidien |

**Attributs du dernier relevé :**

- `date_releve` : Date du relevé
- `heures_base` : Heures en base (contrat BASE)
- `heures_pleines_kwh` : Consommation heures pleines (contrat HPHC)
- `heures_creuses_kwh` : Consommation heures creuses (contrat HPHC)
- `cout_base_euro` : Coût base
- `cout_heures_pleines_euro` : Coût heures pleines
- `cout_heures_creuses_euro` : Coût heures creuses
- `cout_abonnement_euro` : Coût abonnement journalier
- `tempo_ete_hp` / `tempo_ete_hc` : kWh Été HP/HC (contrat OctoTempo)
- `tempo_hiver_hp` / `tempo_hiver_hc` : kWh Hiver HP/HC
- `tempo_rouge_hp` / `tempo_rouge_hc` : kWh Rouge HP/HC
- `cout_tempo_ete_hp_euro` … `cout_tempo_rouge_hc_euro` : coûts estimés par couleur-période

**Attributs du contrat :**

- `prm_id` : Identifiant Point Référence Mesure
- `ledger_id` : Numéro de registre associé
- `agreement` : Type de contrat (BASE ou HPHC)
- `distributor_status` : SERVC (En service) / RESIL (Résilié)
- `meter_kind` : Type de compteur (LINKY, etc.)
- `subscribed_max_power` : Puissance souscrite (kVA)
- `is_teleoperable` : Capacité de téléopération
- `off_peak_label` : Plages horaires heures creuses
- `powered_status` : État alimentation (ALIM/LIMI)

---

### 🔥 Appareil Compteur Gaz (Gazpar)

| Entité       | Type    | Classe   | State Class | Description                          |
| ------------ | ------- | -------- | ----------- | ------------------------------------ |
| Consommation | Capteur | Energy   | Total       | Consommation mensuelle de gaz (kWh)  |
| Coût         | Capteur | Monetary | Total       | Coût mensuel du gaz (€)              |
| Abonnement   | Capteur | Monetary | Total       | Coût mensuel de l'abonnement gaz     |
| Tarif        | Capteur | -        | -           | Prix du kWh gaz (€/kWh, diagnostic)  |
| Contrat      | Capteur | -        | -           | Type de contrat et informations      |
| Dernier relevé | Capteur | Energy | -           | Valeur du dernier relevé du compteur (diagnostic) |
| Consommation annuelle de référence | Capteur | Energy | - | CAR du PCE en kWh (diagnostic) |
| Zone tarifaire | Capteur | - | - | Niveau de prix du PCE, 1 à 6 (diagnostic) |

**Attributs du contrat gaz :**

- `pce_ref` : Référence PCE
- `ledger_id` : Numéro de registre associé
- `gas_nature` : Type de gaz (Naturel/Propane)
- `annual_consumption` : Consommation annuelle estimée (kWh)
- `is_smart_meter` : Compteur communicant (Gazpar)
- `powered_status` : État de la connexion (En service/Coupé)

**Attributs de la consommation et du coût :**

- `current_month` : Mois cumulé (YYYY-MM)
- `readings_count` : Nombre de relevés disponibles, toutes sources confondues
- `source` : Origine des relevés — `measurements` (mesures Gazpar) ou `gasReading` (relevés d'index)
- `tariff_eur_kwh` : Prix du kWh appliqué (capteur Coût)

**Attributs de la consommation annuelle de référence et de la zone tarifaire :**

- `next_annual_consumption` : Prochaine CAR estimée (kWh), si l'API la fournit
- `tariff_option` : Option tarifaire d'acheminement (T1, T2, T3, T4, TP)

> **Note :** la série journalière superpose les sources du moins précis au plus précis — cumuls mensuels, relevés d'index, puis mesures quotidiennes, publiées pour les seuls compteurs Gazpar communicants. Les périodes irrégulières sont réparties sur les jours qu'elles couvrent, un jour sans consommation est conservé à `0`, et rien n'est extrapolé au-delà de la dernière mesure connue (GrDF publie avec quelques jours de retard).

**Attributs du dernier relevé :**

- `date_releve` : Début de la période couverte par le relevé
- `date_fin` : Fin de la période (relevés d'index et cumuls mensuels uniquement)
- `source` : `daily` (mesure quotidienne), `index` (relevé d'index) ou `monthly` (cumul mensuel)
- `cout_euro` : Coût du relevé au tarif en vigueur
- `index_debut` / `index_fin` : Index du compteur (relevés d'index uniquement)

> **Note :** ce capteur affiche le dernier relevé **réel**, jamais une moyenne. Une valeur à `0` signifie donc qu'aucune consommation n'a été mesurée sur cette période, et un compteur sans aucun relevé laisse le capteur vide.

---

### 🚗 Appareil Véhicule Électrique (Octopus Intelligent)

> **Note :** Ces entités ne sont créées que si vous êtes abonné au service Octopus Intelligent et qu'un véhicule électrique est enregistré sur votre compte.
>
> **Contributeur** : [@jeremygovi](https://github.com/jeremygovi) via [PR #31](https://github.com/domodom30/ha-octopus-french/pull/31)

#### Interrupteur

| Entité          | Type         | Description                                                               |
| --------------- | ------------ | ------------------------------------------------------------------------- |
| Recharge rapide | Interrupteur | Active/désactive la recharge rapide immédiate (mode BOOSTING) hors planning |
| Contrôle intelligent | Interrupteur | Suspend/rétablit le pilotage automatique Octopus (empêche l'interruption d'une charge non planifiée, sans coût de boost) |

**Attributs de l'interrupteur :**
- `current` : État de connexion du véhicule (LIVE/autre)
- `current_state` : État actuel de charge détaillé (BOOSTING, SMART_CONTROL_IN_PROGRESS, etc.)
- `refusal_reasons` : Liste des raisons de refus si l'action a échoué
  - `BC_DEVICE_DISCONNECTED` : Véhicule non connecté
  - `BC_DEVICE_FULLY_CHARGED` : Batterie déjà pleine
  - `BC_DEVICE_NOT_READY` : Dispositif non prêt
  - Autres codes d'erreur API

#### Entités de configuration

| Entité                  | Type   | Plage        | Description                                                |
| ----------------------- | ------ | ------------ | ---------------------------------------------------------- |
| Cible SOC               | Number | 0-100% (5%)  | Niveau de charge souhaité pour la batterie                 |
| Heure cible de recharge | Select | 00:00-23:30  | Heure à laquelle la charge doit être terminée              |

**Fonctionnement :**
- Les valeurs sont appliquées à tous les jours de la semaine
- Le système Octopus Intelligent calcule automatiquement l'heure de début de charge optimale
- Les modifications sont envoyées immédiatement à l'API Octopus

#### Capteurs de monitoring

| Entité                       | Type    | Description                                                         |
| ---------------------------- | ------- | ------------------------------------------------------------------- |
| Statut de charge             | Capteur | État actuel du véhicule et de la charge                             |
| Cible SOC semaine            | Capteur | Niveau de charge cible configuré pour les jours de semaine (%)      |
| Heure cible semaine          | Capteur | Heure de fin de charge cible pour les jours de semaine              |
| Cible SOC weekend            | Capteur | Niveau de charge cible configuré pour le weekend (%)                |
| Heure cible weekend          | Capteur | Heure de fin de charge cible pour le weekend                        |
| Fenêtres dispatch planifiées | Capteur | Créneaux de recharge intelligente planifiés (format JSON)           |
| Smart-charge en cours        | Capteur binaire | `on` quand une fenêtre pilotée (`SMART`) annoncée couvre l'instant présent |
| Smart-charges terminées      | Capteur (diagnostic) | Fin de la dernière recharge pilotée ; historique, totaux par mois de charge et 20 dernières sessions en attributs |
| Énergie smart-charge         | Capteur | Cumul en kWh des recharges pilotées (`total_increasing`, compté à la publication par l'API) |
| Énergie smart-charge hors HC | Capteur | Part du cumul hors heures creuses (prorata de durée) ; créé seulement pour un compte à un seul PRM avec heures creuses connues |

**États possibles du capteur de statut :**
- `SMART_CONTROL_CAPABLE` : Véhicule prêt, contrôle intelligent disponible
- `BOOSTING` : Recharge rapide (boost) en cours
- `SMART_CONTROL_IN_PROGRESS` : Recharge intelligente planifiée en cours
- `CHARGING` : En charge
- `NOT_CONNECTED` : Véhicule non connecté
- `READY` : Prêt à charger
- Et autres états spécifiques API

**Attributs des capteurs :**
- `device_id` : Identifiant unique du véhicule
- `name` : Nom du véhicule configuré dans Octopus
- `current` : État de connexion actuel
- `planned_dispatches` : Liste des créneaux de charge (start/end)

#### 🎯 Cas d'usage

**Automatisation : Boost avant départ**
```yaml
automation:
  - alias: "Recharge rapide avant 8h"
    trigger:
      - platform: time
        at: "07:00:00"
    condition:
      - condition: numeric_state
        entity_id: sensor.vehicule_weekday_target_soc
        below: 80
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.vehicule_bump_charge
```

**Notification si recharge refusée**
```yaml
automation:
  - alias: "Alerte boost refusé"
    trigger:
      - platform: state
        entity_id: switch.vehicule_bump_charge
        attribute: refusal_reasons
    condition:
      - condition: template
        value_template: "{{ trigger.to_state.attributes.refusal_reasons | length > 0 }}"
    action:
      - service: notify.mobile_app
        data:
          title: "⚠️ Recharge refusée"
          message: >
            Raison : {{ trigger.to_state.attributes.refusal_reasons | join(', ') }}
```

---

## 📊 Intégration Tableau de bord Énergie

Cette intégration est **entièrement compatible** avec le tableau de bord Énergie de Home Assistant et importe automatiquement l'historique des consommations.

### ✨ Import automatique des statistiques

L'intégration importe automatiquement l'historique de vos consommations et coûts dans Home Assistant :

- **Import complet** lors de la première installation
- **Mise à jour incrémentale** lors des rafraîchissements suivants
- **Coûts basés sur les montants réels de l'API** (exacts même après un changement de tarif)
- **Compatible** avec le tableau de bord Énergie

### Instructions de configuration

1. Allez dans **Paramètres** → **Tableaux de bord** → **Énergie**
2. Cliquez sur **"Ajouter une consommation"**

#### Pour un contrat BASE :

- **Consommation depuis le réseau** : `sensor.linky_XXXXXX_conso_base`
- **Coût** (optionnel) : la statistique importée `octopus_french:<PRM>_cost_base`

#### Pour un contrat HPHC :

- **Consommation depuis le réseau** :
  - Heures pleines : `sensor.linky_XXXXXX_conso_hp`
  - Heures creuses : `sensor.linky_XXXXXX_conso_hc`
- **Coût** (optionnel) : les statistiques importées `octopus_french:<PRM>_cost_peak_hours` et `octopus_french:<PRM>_cost_off_peak_hours`

#### Pour un contrat OctoTempo :

- **Consommation depuis le réseau** (6 capteurs) :
  - `sensor.linky_XXXXXX_energy_tempo_ete_hp`
  - `sensor.linky_XXXXXX_energy_tempo_ete_hc`
  - `sensor.linky_XXXXXX_energy_tempo_hiver_hp`
  - `sensor.linky_XXXXXX_energy_tempo_hiver_hc`
  - `sensor.linky_XXXXXX_energy_tempo_rouge_hp`
  - `sensor.linky_XXXXXX_energy_tempo_rouge_hc`
- **Coût** (optionnel) : une statistique importée par couleur-période, `octopus_french:<PRM>_cost_tempo_<couleur>_<période>`

#### Pour le gaz :

- **Consommation de gaz** : `sensor.gazpar_XXXXXX_consumption` — attention, ce capteur est un **cumul mensuel** : le tableau de bord n'affichera qu'un seul point par mois.
- **Pour une courbe au jour le jour**, sélectionnez plutôt la statistique importée `octopus_french:<PCE>_consumption` (et `octopus_french:<PCE>_cost` pour le coût). Elle porte le détail journalier : les mesures quotidiennes des compteurs communicants, ou la répartition des relevés d'index pour les autres.

> Ces statistiques ne sont pas des entités : on les retrouve dans **Outils de développement** → **Statistiques**, et dans le sélecteur « Ajouter une consommation » du tableau de bord Énergie.

### Visualisation dans l'historique

Grâce à l'import automatique des statistiques :

- Vos **données historiques** apparaissent immédiatement dans les graphiques
- L'historique complet est disponible depuis le **début du mois en cours**
- Les **coûts** sont également importés et visibles dans le tableau de bord

> **Relevés à J+2** : Enedis transmet la consommation avec un à deux jours de retard, d'où l'écart entre l'attribut « Dernière date importée » et la date de dernière mise à jour du capteur. Les capteurs « mois en cours » (électricité) ne passent au mois suivant qu'à l'arrivée du premier relevé de ce mois : les premiers jours, ils affichent encore le mois précédent, indiqué par l'attribut `current_month`.
>
> Pour un graphique mensuel (carte **Graphique de statistiques**, ApexCharts…), préférez les statistiques importées `octopus_french:<PRM>_cost_*` / `_energy_*` avec une période **mois** et le type **variation** : chaque jour y est daté précisément.

> **Relevés à J+2** : Enedis transmet la consommation avec un à deux jours de retard, d'où l'écart entre l'attribut « Dernière date importée » et la date de dernière mise à jour du capteur. Les capteurs « mois en cours » (électricité) ne passent au mois suivant qu'à l'arrivée du premier relevé de ce mois : les premiers jours, ils affichent encore le mois précédent, indiqué par l'attribut `current_month`.
>
> Pour un graphique mensuel (carte **Graphique de statistiques**, ApexCharts…), préférez les statistiques importées `octopus_french:<PRM>_cost_*` / `_energy_*` avec une période **mois** et le type **variation** : chaque jour y est daté précisément.

---

## 🤖 Services

### `octopus_french.force_update`

Force un rafraîchissement immédiat des données depuis l'API Octopus Energy.

**Exemple :**

```yaml
service: octopus_french.force_update
```

**Utilisation recommandée :**

- Après une modification de contrat
- Pour obtenir les dernières données sans attendre l'intervalle automatique
- En cas de problème de synchronisation

### `octopus_french.probe_measurement_granularity`

Diagnostic **en lecture seule** (administrateur) : une seule requête de mesures sur la veille pour savoir si l'API expose une courbe infra-journalière du Linky. Réponse uniquement `{frequency, available, step_minutes, reason}` (`reason` : `ok`, `empty`, `rejected`, `no_meter`, `no_entry`) ; aucune valeur de consommation, date, identifiant ni corps de réponse n'est renvoyé ni journalisé.

```yaml
service: octopus_french.probe_measurement_granularity
data:
  frequency: HALF_HOUR_INTERVAL # ou HOUR_INTERVAL
```

### Attribut `daily_hp_hc_month` (capteur `latest_reading`)

Tableau journalier du mois courant (jours calendaires 00h-24h, heure de Paris), sans appel API supplémentaire :

```yaml
daily_hp_hc_month:
  - { date: "2026-12-01", hp_kwh: 10.2, hc_kwh: 31.5 }
```

Un registre absent du relevé vaut `null` (jamais `0`). Sert de base au comparatif Octopus vs Tempo de la carte maison-panel.

Le capteur `credit_estimate` expose de même `credit_par_jour` (`{"2026-12-13": 1.09, …}`, EUR, jour de début de session en heure de Paris, mois courant) : la somme des jours égale l'état du capteur.

---

## 💡 Exemples d'automatisations

### Notification en cas de facture élevée

```yaml
automation:
  - alias: "Alerte facture élevée"
    trigger:
      - platform: numeric_state
        entity_id: sensor.compte_octopus_energy_facture_electricite
        above: 100
    action:
      - service: notify.mobile_app_votre_telephone
        data:
          title: "💰 Alerte facture élevée"
          message: >
            Votre facture d'électricité est de
            {{ states('sensor.compte_octopus_energy_facture_electricite') }}€
```

### Suivi de consommation quotidienne

```yaml
automation:
  - alias: "Rapport consommation quotidien"
    trigger:
      - platform: time
        at: "22:00:00"
    action:
      - service: notify.mobile_app_votre_telephone
        data:
          title: "⚡ Rapport du jour"
          message: >
            Consommation aujourd'hui :
            {{ state_attr('sensor.linky_XXXXXX_latest_reading', 'heures_pleines_kwh') | float(0) +
               state_attr('sensor.linky_XXXXXX_latest_reading', 'heures_creuses_kwh') | float(0) }} kWh

            Coût estimé :
            {{ state_attr('sensor.linky_XXXXXX_latest_reading', 'cout_heures_pleines_euro') | float(0) +
               state_attr('sensor.linky_XXXXXX_latest_reading', 'cout_heures_creuses_euro') | float(0) }} €
```

### OctoTempo — Alerte de jour rouge pour demain

Le capteur `tempo_color_tomorrow` passe à `ROUGE` dès l'annonce du lendemain
(sinon il porte la saison). L'exemple ci-dessous déclenche une notification à ce
moment-là.

```yaml
automation:
  - alias: "OctoTempo — Jour rouge demain"
    trigger:
      - platform: state
        entity_id: sensor.linky_XXXXXX_tempo_color_tomorrow
        to: "ROUGE"
    action:
      - service: notify.mobile_app_votre_telephone
        data:
          title: "OctoTempo — Jour rouge demain"
          message: "Un jour rouge est annoncé pour demain."
```

Les notifications d'Octopus restent utiles si le calendrier externe est indisponible.

### OctoTempo — Changement de saison

Hors jour rouge, `tempo_color_tomorrow` porte la saison du lendemain. Il sert donc
aussi à anticiper le changement de plages horaires entre l'été et l'hiver.

```yaml
automation:
  - alias: "OctoTempo — Changement de saison demain"
    trigger:
      - platform: state
        entity_id: sensor.linky_XXXXXX_tempo_color_tomorrow
        to:
          - "ETE"
          - "HIVER"
    condition:
      - condition: template
        value_template: >
          {{ trigger.from_state.state in ['ETE', 'HIVER']
             and trigger.to_state.state != trigger.from_state.state }}
    action:
      - service: notify.mobile_app_votre_telephone
        data:
          title: "OctoTempo — changement de saison"
          message: >
            Demain passe en {{ trigger.to_state.state }}.
            Les plages heures creuses changent en conséquence.
```

### OctoTempo — Suivi du tarif en cours

```yaml
automation:
  - alias: "OctoTempo — Notification passage en Rouge HP"
    trigger:
      - platform: template
        value_template: >
          {{ states('sensor.linky_XXXXXX_tempo_color_today') == 'ROUGE'
             and is_state('binary_sensor.linky_XXXXXX_hc_active', 'off') }}
    action:
      - service: notify.mobile_app_votre_telephone
        data:
          title: "🔴 Rouge HP en cours"
          message: >
            Tarif actif : {{ states('sensor.linky_XXXXXX_tempo_current_rate') }} €/kWh.
            Limitez votre consommation.
```

### OctoTempo — Délestage automatique les jours rouges HP

```yaml
automation:
  - alias: "OctoTempo — Délestage chauffe-eau Rouge HP"
    trigger:
      - trigger: state
        entity_id: sensor.linky_XXXXXX_tempo_color_today
        to: "ROUGE"
      - trigger: state
        entity_id: binary_sensor.linky_XXXXXX_hc_active
        to: "off"
    condition:
      - condition: state
        entity_id: sensor.linky_XXXXXX_tempo_color_today
        state: "ROUGE"
      - condition: state
        entity_id: binary_sensor.linky_XXXXXX_hc_active
        state: "off"
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.chauffe_eau
```

### Alerte statut de paiement

```yaml
automation:
  - alias: "Alerte paiement programmé"
    trigger:
      - platform: state
        entity_id: sensor.compte_octopus_energy_facture_electricite
        attribute: payment_status
        to: "scheduled"
    action:
      - service: notify.notify
        data:
          title: "💳 Paiement programmé"
          message: >
            Un paiement de {{ states('sensor.compte_octopus_energy_facture_electricite') }}€
            est prévu le {{ state_attr('sensor.compte_octopus_energy_facture_electricite', 'expected_payment_date') }}
```

### Surveillance de l'index du compteur

```yaml
automation:
  - alias: "Mise à jour index mensuelle"
    trigger:
      - platform: time
        at: "01:00:00"
    condition:
      - condition: template
        value_template: "{{ now().day == 1 }}"
    action:
      - service: notify.notify
        data:
          title: "📊 Index du mois"
          message: >
            Index début de mois :
            HP: {{ states('sensor.linky_XXXXXX_index_hp') }} kWh
            HC: {{ states('sensor.linky_XXXXXX_index_hc') }} kWh
```

---

## ⚡ Recharge Intelligente Octopus Intelligent (Détails)

> **Contributeur** : [@jeremygovi](https://github.com/jeremygovi) via [PR #31](https://github.com/domodom30/ha-octopus-french/pull/31)

### 📋 Présentation

Octopus Energy propose un service « [Intelligent Octopus](https://octopusenergy.fr/intelligent-octopus) » permettant de planifier la recharge d'un véhicule électrique à tarif réduit (8 cts/kWh).

Cette intégration ajoute le **support complet** de cette fonctionnalité dans Home Assistant avec contrôles, capteurs et automatisations.

### 🔋 Capteur binaire « Smart-charge en cours » (`binary_sensor.<véhicule>_smart_charge_en_cours`)

`on` quand une fenêtre `SMART` annoncée par Octopus (`flexPlannedDispatches`) couvre l'instant présent. Règle, dans l'ordre :

1. `off` si le contrôle intelligent est suspendu, ou si l'état du véhicule est `BOOSTING`, `SMART_CONTROL_OFF`, `SMART_CONTROL_NOT_AVAILABLE`, `LOST_CONNECTION`, `RETIRED` ou `PENDING_RETIREMENT` ;
2. `on` si une fenêtre `SMART` mémorisée vérifie début ≤ maintenant < fin ;
3. `off` sinon (les fenêtres `BOOST` et `TEST` ne comptent pas).

Le statut `SMART_CONTROL_IN_PROGRESS` seul ne rend jamais le capteur `on` : il signifie aussi « programmé » et n'est exposé que par l'attribut `smart_control_hint`. Le capteur est `unavailable` tant qu'aucune réponse exploitable n'a été reçue depuis le démarrage, et 60 min après la dernière. Un dispatch lancé sans avoir été annoncé n'est pas détecté en temps réel. Dans une automatisation, traiter `unavailable` comme `off`.

Attributs : `current_start`, `current_end`, `next_start` (ISO 8601 UTC), `smart_control_hint`, `is_suspended`, `planned_fetched_at`.

### 📊 Historique des smart-charges

Pour chaque véhicule : capteurs **Smart-charges terminées** (diagnostic), **Énergie smart-charge** et **Énergie smart-charge hors HC** (`total_increasing`, kWh), et événement `octopus_french_dispatch_completed` pour chaque nouvelle session.

- **Collecte** : `chargingSessions` par véhicule (pages de 20, 5 pages au plus), au plus une collecte toutes les 30 min de temps écoulé, plus une collecte dès la fin d'une fenêtre pilotée annoncée. Repli sur `completedDispatches` (compte à un seul véhicule) si `chargingSessions` n'est pas activé. Un échec de collecte est retenté au créneau suivant et n'affecte pas les autres capteurs.
- **Énergie pilotée d'une session** : somme des dispatches `SMART` si tous ont une énergie, sinon énergie de la session `SMART`, sinon inconnue (aucun crédit). Une recharge rapide (`BOOST`) ou un essai (`TEST`) ne compte pas.
- **Cumuls** : crédit monotone par session ; une valeur qui baisse n'est jamais retranchée (attribut `overcredited_kwh`). Ils augmentent à la **publication** par l'API, pas à l'heure de charge : pour comparer au relevé Octopus, utiliser les totaux **par mois de charge** de « Smart-charges terminées ».
- **Hors heures creuses** : réparti au prorata de la durée hors des plages HC (heure de Paris, changement d'heure géré), à puissance supposée constante ; disponible pour un compte à un seul PRM avec HC.
- **Totaux mensuels** : `null` pour tout mois non entièrement couvert par des lectures complètes (par exemple le mois du premier démarrage), jamais 0 par défaut.
- **Limites** : la profondeur d'historique servie par l'API n'est pas garantie (`history_depth_observed_days` est une valeur observée) ; une panne plus longue qu'elle laisse des sessions manquantes et rend les totaux concernés `null` si `history_complete` est faux. Un dispatch non annoncé est rattrapé ici, pas détecté en temps réel.
- **Stockage** : `.storage/octopus_french.dispatches.<entry_id>`, supprimé avec l'intégration.

### 🎛️ Contrôles

#### Interrupteur Recharge Rapide (`switch.bump_charge`)

Déclenche ou annule une recharge immédiate hors planning.

- **ON** : Active le mode BOOSTING pour une recharge instantanée
- **OFF** : Désactive pour reprendre le planning intelligent
- **Attributs** : Affiche les raisons de refus en cas d'échec (`refusal_reasons`)

#### Number : Cible SOC (`number.target_soc`)

Définit le niveau de charge souhaité (State of Charge).

- **Plage** : 0-100%
- **Pas** : 5% pour un ajustement précis
- **Application** : Appliqué à tous les jours de la semaine

#### Select : Heure Cible (`select.target_time`)

Définit l'heure de fin de charge souhaitée.

- **Créneaux** : 30 minutes (00:00, 00:30, 01:00, ..., 23:30)
- **Planification** : Le système Octopus calcule automatiquement l'heure de début optimale

### 📊 Capteurs de Monitoring

| Capteur | ID | Description |
|---------|----|-----------  |
| **Statut du Dispositif VE** | `sensor.vehicle_status` | État courant du véhicule |
| **Cible SOC Semaine** | `sensor.weekday_target_soc` | Niveau de charge cible (%) pour les jours de semaine |
| **Heure Cible Semaine** | `sensor.weekday_target_time` | Heure de fin de charge pour les jours de semaine |
| **Cible SOC Weekend** | `sensor.weekend_target_soc` | Niveau de charge cible (%) pour le weekend |
| **Heure Cible Weekend** | `sensor.weekend_target_time` | Heure de fin de charge pour le weekend |
| **Fenêtres de Dispatch** | `sensor.planned_dispatches` | Créneaux de recharge planifiés (format JSON) |
| **Smart-charge en cours** | `binary_sensor.<véhicule>_smart_charge_en_cours` | `on` pendant une fenêtre pilotée (`SMART`) annoncée |
| **Smart-charges terminées** | `sensor.<véhicule>_smart_charges_terminees` | Dernière recharge pilotée ; historique en attributs (diagnostic) |
| **Énergie smart-charge** | `sensor.<véhicule>_energie_smart_charge` | Cumul kWh des recharges pilotées |
| **Énergie smart-charge hors HC** | `sensor.<véhicule>_energie_smart_charge_hors_hc` | Cumul kWh hors heures creuses ; seulement si un seul PRM avec heures creuses connues |
| **Crédit cagnotte estimé mois en cours** | `sensor.credit_cagnotte_estime_mois_en_cours` (nom selon la langue) | Estimation (0,08 €/kWh à plat) du crédit des smart-charges du mois, cumul persistant depuis le 13/12/2026 ; variante tarifs HP/HC, solde cagnotte réel et diagnostic de collecte en attributs |

### 🔌 Codes d'État

**États du véhicule (`sensor.vehicle_status`) :**

| Code | Signification |
|------|--------------|
| `SMART_CONTROL_CAPABLE` | Véhicule prêt pour le contrôle intelligent |
| `BOOSTING` | Recharge rapide en cours (bump charge actif) |
| `SMART_CONTROL_IN_PROGRESS` | Recharge intelligente en cours |
| `CHARGING` | Recharge en cours |
| `NOT_CONNECTED` | Véhicule non connecté |

**Raisons de refus (attribut `refusal_reasons` du switch) :**

| Code | Signification |
|------|--------------|
| `BC_DEVICE_DISCONNECTED` | Véhicule non connecté à la borne |
| `BC_DEVICE_FULLY_CHARGED` | Véhicule déjà pleinement chargé |
| `BC_DEVICE_NOT_READY` | Dispositif non prêt à charger |

### 💡 Exemples d'Utilisation

#### Activer une recharge rapide

```yaml
service: switch.turn_on
target:
  entity_id: switch.vehicule_bump_charge
```

#### Définir une cible de 80%

```yaml
service: number.set_value
target:
  entity_id: number.vehicule_target_soc
data:
  value: 80
```

#### Planifier une charge pour 7h30

```yaml
service: select.select_option
target:
  entity_id: select.vehicule_target_time
data:
  option: "07:30"
```

#### Automatisation complète

```yaml
automation:
  - alias: "Charge VE à 80% pour 7h chaque soir"
    trigger:
      - platform: time
        at: "22:00:00"
    condition:
      - condition: state
        entity_id: binary_sensor.workday_sensor
        state: "on"
    action:
      - service: number.set_value
        target:
          entity_id: number.vehicule_target_soc
        data:
          value: 80
      - service: select.select_option
        target:
          entity_id: select.vehicule_target_time
        data:
          option: "07:00"
```

#### Notifications de statut

```yaml
automation:
  - alias: "Notifier quand la recharge boost démarre"
    trigger:
      - platform: state
        entity_id: sensor.vehicle_status
        to: "BOOSTING"
    action:
      - service: notify.mobile_app
        data:
          title: "⚡ Recharge rapide activée"
          message: "Votre véhicule est en mode BOOSTING"
```

---

## 🗑️ Désinstallation

1. Allez dans **Paramètres** → **Appareils et services**
2. Trouvez **Octopus Energy France**, ouvrez le menu (⋮) de l'entrée et choisissez **Supprimer**
3. Si installée via HACS : ouvrez **HACS**, recherchez l'intégration, menu (⋮) → **Supprimer**, puis redémarrez Home Assistant

> **Note** : les statistiques long-terme importées (identifiants `octopus_french:*`) restent dans la base du recorder après la désinstallation. Pour les purger, allez dans **Outils de développement** → **Statistiques** et cliquez sur **Corriger** (ou l'icône de suppression) en face des entrées `octopus_french` orphelines.

---

## 🔧 Dépannage

### Les entités n'apparaissent pas

- ✅ Vérifiez que vos identifiants sont corrects
- ✅ Assurez-vous que votre compte a des compteurs actifs
- ✅ Redémarrez Home Assistant après l'installation
- ✅ Vérifiez les logs : `Paramètres → Système → Logs`

### Les données ne se mettent pas à jour

- ✅ Utilisez le service `octopus_french.force_update` pour forcer le rafraîchissement
- ✅ Vérifiez la connectivité API dans les logs Home Assistant
- ✅ Consultez l'état de l'API Octopus Energy sur leur site

### Compteurs résiliés

- ℹ️ Les compteurs résiliés (statut `RESIL` et `LIMI`) sont automatiquement exclus
- ℹ️ Seuls les compteurs actifs apparaissent dans l'intégration

### Données de consommation manquantes

- ⏱️ Certaines données peuvent prendre 24-48h après l'installation du compteur
- ⏱️ Les relevés quotidiens sont mis à jour avec un délai de 24h
- ✅ Vérifiez la disponibilité des données sur le site Octopus Energy

### Les statistiques n'apparaissent pas dans le tableau de bord Énergie

- ✅ Patientez quelques minutes après l'installation (import en cours)
- ✅ Consultez les logs pour d'éventuelles erreurs d'import
- ✅ Forcez une mise à jour avec le service `force_update`

### Les options de prix sont grisées dans la configuration du gaz

Dans « Sélectionnez comment Home Assistant doit suivre les coûts du gaz consommé », les options *Utiliser une entité avec le prix actuel* et *Utiliser un prix statique* sont désactivées, et le capteur `sensor.gazpar_<PCE>_tarif` reste donc inaccessible.

C'est le comportement normal de Home Assistant lorsque la consommation vient d'une **statistique importée** (`octopus_french:<PCE>_consumption`). Le coût à la volée est calculé par un capteur qui écoute les changements d'état de l'entité de consommation ; une statistique n'étant pas une entité, ce calcul est impossible et l'interface grise l'option plutôt que d'accepter un réglage sans effet.

- 💡 Pour garder le détail journalier : choisissez *Utiliser une entité qui suit le coût total* et sélectionnez `octopus_french:<PCE>_cost`, qui suit exactement la même série.
- 💡 Pour utiliser un prix : passez la consommation sur l'entité `sensor.gazpar_<PCE>_consommation` (configuration B ci-dessus), au prix d'une granularité mensuelle.

### Le coût du gaz reste figé

Vérifiez que le champ Coût ne pointe pas sur une statistique orpheline : renommer une entité laisse son ancienne statistique en base, toujours sélectionnable mais plus jamais alimentée. Dans **Outils de développement** → **Statistiques**, les entrées sans entité associée sont signalées.

### Problèmes d'authentification

- 🔐 L'intégration gère automatiquement le rafraîchissement des tokens
- 🔐 En cas d'erreur répétée, supprimez et réinstallez l'intégration
- 🔐 Vérifiez que vous pouvez vous connecter sur le site Octopus Energy

---

## 📝 Notes techniques

### Fréquence de mise à jour

- **Données de consommation** : Toutes les 60 minutes (Intelligent : 5 minutes)
- **Relevés Linky** : Disponibles avec ~24h de décalage
- **Index des compteurs** : Mis à jour quotidiennement
- **Factures** : Mises à jour en temps réel

### Gestion de l'historique

- L'intégration importe **tout l'historique du mois en cours** lors de la première installation
- Les mises à jour suivantes ajoutent uniquement les **nouvelles données**
- Les statistiques sont stockées avec des **IDs uniques** par capteur
- Format des statistiques : **somme cumulative** (compatible Énergie)

### Structure des données

- **Dates** : Format ISO 8601 avec timezone UTC
- **Consommations** : En kWh avec 2 décimales
- **Coûts** : En euros avec 2 décimales
- **Index** : En kWh sans décimale

---

## 🆘 Support

- 🐛 **Problèmes** : [GitHub Issues](https://github.com/domodom30/ha-octopus-french/issues)
- 💬 **Discussions** : [GitHub Discussions](https://github.com/domodom30/ha-octopus-french/discussions)
- 📖 **Documentation** : [Wiki](https://github.com/domodom30/ha-octopus-french/wiki)


---

## 📜 Note

Cette intégration n'est pas officielle et n'est pas affiliée à Octopus Energy.

## Don

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)
