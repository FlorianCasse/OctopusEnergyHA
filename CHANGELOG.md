## [4.8.0] - 2026-12-14

### ✨ Nouveauté — tableau journalier HP/HC du mois (comparatif Octopus vs Tempo)

Le capteur `latest_reading` expose l'attribut `daily_hp_hc_month` : une entrée par jour calendaire (00h-24h, heure de Paris) du mois courant, `{date, hp_kwh, hc_kwh}`. Un registre absent du relevé vaut `null` (jamais 0). Aucune requête API en plus : ce sont les relevés journaliers déjà lus. Remis à zéro avec le mois.

Le capteur `credit_estimate` expose aussi l'attribut `credit_par_jour` : crédit plat (EUR) du mois courant **par jour calendaire de début de session (heure de Paris)**, dérivé des sessions déjà dédoublonnées (aucun appel API ; une session à cheval sur minuit compte à son jour de début ; BOOST exclu). La somme des jours égale l'état du capteur. Permet d'arrêter le crédit au dernier jour valorisé d'un comparatif.

### 🔍 Diagnostic — service `probe_measurement_granularity`

Service administrateur en **lecture seule** : une requête de mesures sur la veille (`HALF_HOUR_INTERVAL` par défaut, ou `HOUR_INTERVAL`) pour savoir si une courbe infra-journalière existe. Il ne renvoie que `{frequency, available, step_minutes, reason}` ; aucune valeur, date, identifiant ni corps de réponse n'est renvoyé ni journalisé. Une fréquence refusée par l'API donne `reason: rejected`.

## [4.7.0] - 2026-12-13

### ✨ Nouveauté — crédit cagnotte estimé du mois (mode ESTIMATION)

Nouveau capteur `credit_estimate` (« Crédit cagnotte estimé mois en cours », EUR, `state_class: total`, précision 2, unique_id `octopus_french_<compte>_credit_estimate`). **Estimation, pas un chiffre Octopus** : aucun appel API ni lecture du ledger en plus, uniquement les sessions et valeurs que l'intégration lit déjà.

- Cumul **persistant** (Store `octopus_french.credit_estimate.<entry>`), dédoublonné par (véhicule, début de session) : une session n'est comptée qu'une fois ; si son énergie change, le cumul est ajusté par différence ; une session S1 contenue dans une session S2 n'est pas comptée deux fois.
- Début du cumul = 2026-12-13 (première observation), aucun rattrapage avant. Remise à zéro au 1er du mois (heure de Paris) ; le mois précédent reste en attribut (`mois_precedent` : crédit, kWh, sessions, variante B).
- Hypothèse (attribut `hypothese`) : toutes les sessions sont comptées comme pilotées, type `UNKNOWN` inclus (S2 en panne) ; une session identifiée `BOOST` est exclue.
- Règle par défaut : **0,08 €/kWh à plat** (constante `CREDIT_ESTIMATE_FLAT_EUR_PER_KWH`).
- Attributs : variante mode B `kWh_HP × (tarif_HP − 0,08) + kWh_HC × (tarif_HC − 0,08)` (tarifs lus dans les contrats actifs, répartition HP/HC au prorata de la durée selon le planning HC de l'intégration ; `None` si planning ou tarifs absents, le plat reste calculé), kWh HP/HC, nombre de sessions, `cumul_depuis`, `solde_cagnotte_debut_cumul` (lu au premier démarrage puis figé), `solde_cagnotte_actuel`, `variation_reelle_eur`.
- Perte de sessions : S1 ne remonte que ~12 h ; la collecte a lieu toutes les 30 min, donc aucun trou en fonctionnement normal. Un silence de plus de 12 h entre deux collectes réussies servies par S1 seul (HA arrêté, API en échec) lève `collecte_possible_trou` (avec `derniere_collecte_reussie`, `trou_detecte_le`). Aucun rattrapage n'est inventé.

## [4.6.2] - 2026-12-13

### 🔍 Diagnostic — `payment_status` des capteurs Facture

Observation : `payment_status: failed` alors qu'aucun paiement en échec n'est visible dans le compte. Doc publique Kraken (developer.oefr-kraken.energy, `paymentRequests` / `PaymentRequestType`) : `paymentStatus` est une `String` libre (valeurs non documentées ; seule la valeur normalisée en minuscules est connue côté capteur), `paymentRequest` n'a ni tri ni filtre documentés, et le nœud n'a aucun lien facture/ledger ni autre date que `expectedPaymentDate`. La cause n'est pas établie : un changement de statut entre deux lectures ne prouve ni l'ordre initial ni un nouvel essai réussi sur la même facture.

- Valeur native et attributs existants **inchangés** (première demande renvoyée par l'API).
- La requête lit 10 demandes ; nouveaux attributs de diagnostic sans identifiant : `payment_requests_seen`, `payment_requests_total`, `payment_requests_sample_incomplete` (vrai = il en existe d'autres, l'échantillon peut ne pas contenir les plus récentes), `recent_payment_requests` (3 plus récentes de l'échantillon par échéance : position d'origine dans la page API, statut, date, montants). Le premier nœud est lu avant tout filtrage ; s'il est nul, comportement 4.6.1 (pas de données).

## [4.6.1] - 2026-12-13

### 🐛 Correctif — historique des smart-charges : repli S1 sur toute erreur S2

Observation réelle : `chargingSessions` répond `KT-CT-7899` (erreur interne Kraken) ; l'erreur générique n'était pas rattrapée dans `_collect_device`, donc `completedDispatches` (S1) n'était jamais appelée et `history_source` restait `none`. Toute réponse S2 inexploitable bascule désormais sur S1 **dans la même collecte** (un seul véhicule), S2 étant retentée à la collecte suivante.

### 🔍 Diagnostic

- Un warning par changement de cause (chemin `s2_full` / `s2_reduced` / `s1` / `s1_failed` / `none`, nature de l'échec, codes `extensions.errorCode`, `path` GraphQL), jamais de message, d'identifiant ni de montant ; une ligne info au retour de S2.
- Plus de warning GraphQL brut pour S1/S2 (un message peut contenir un numéro de compte) ; authentification et quota inchangés.
- Le repli S1 ne termine jamais l'import initial S2 : le rattrapage historique ne déclenche aucun événement, seule une charge réellement nouvelle en déclenche un (base d'événements séparée pour S1, pas de doublon quand S2 absorbe une session S1).
- Causes S2 et S1 séparées, agrégées par collecte (un appareil en échec à côté d'un sain ne journalise qu'une fois), diagnostic finalisé après le comptage des HTTP 400 avec la raison de désactivation conservée.
- Requêtes d'historique : le corps d'une réponse HTTP en erreur (dont HTTP 400) n'est plus journalisé, seuls le code Kraken et le chemin GraphQL sont conservés ; une erreur de quota (KT-CT-1199) garde la pause et l'arrêt de la collecte sans message brut.
- Premier repli S1 après un import S2 complet : la couverture S2 (curseur) distingue une charge nouvelle (un événement, sans doublon au retour de S2) du rattrapage (silence). Le mode S2 réellement tenté (`s2_full`/`s2_reduced`) figure dans la cause, le warning et le diagnostic.
- Le diagnostic expose ces mêmes champs (`dispatch_history.collection`).
- Vérifié contre la doc publique Kraken FR (developer.oefr-kraken.energy) : requête S2/S1 conforme (`chargingSessions(after: DateTime, first: Int)`, `pageInfo.endCursor: DateTime`, champs de `SmartFlexChargingSession`, `completedDispatches`) ; `KT-CT-7899` est listé sur tous les champs, la cause côté compte reste une hypothèse.

## [4.6.0] - 2026-12-13

### ✨ Nouveauté — Intelligent Octopus : historique des smart-charges

L'intégration conserve désormais l'historique des recharges **pilotées** (les dispatches terminés disparaissent de l'API) et en tire des kWh, par véhicule :

- **Smart-charges terminées** (diagnostic) : fin de la dernière session `SMART` ; attributs `history_source`, `history_complete`, `history_depth_observed_days`, `last_refresh`, `overcredited_kwh`, `sessions` (les 20 dernières) et quatre totaux **par mois de charge** (`smart_kwh_current_month`, `smart_outside_hc_kwh_current_month`, `smart_kwh_previous_month`, `smart_outside_hc_kwh_previous_month`), `null` quand une valeur manque ou que le mois n'est pas entièrement couvert par des lectures complètes (jamais 0 par défaut).
- **Énergie smart-charge** et **Énergie smart-charge hors HC** : cumuls en kWh (`total_increasing`), comptés à la publication par l'API ; le second n'existe que pour un compte à un seul PRM avec des heures creuses connues, la répartition HC/hors HC étant faite au prorata de la durée (puissance supposée constante).
- Événement **`octopus_french_dispatch_completed`** à chaque nouvelle session (rien au premier import ni sur une simple mise à jour).

Source : `chargingSessions` (par véhicule, paginée, 30 min de temps écoulé entre deux collectes) ; repli sur `completedDispatches` si le champ n'est pas activé sur le compte (un seul véhicule). Un enregistrement de repli n'est compté comme smart-charge que s'il est corroboré par une fenêtre annoncée ou confirmé par `chargingSessions`. Le crédit est **monotone** par session : une valeur qui baisse n'est jamais retranchée (écart visible dans `overcredited_kwh`). L'historique est stocké dans `.storage/octopus_french.dispatches.<entry_id>` (400 jours, 2 000 sessions) et supprimé avec l'entrée.

À noter : aucune de ces requêtes n'a été validée sur un compte réel ; si le champ est désactivé, l'intégration le détecte et bascule seule. Une panne de collecte ne fait jamais échouer les capteurs existants.

### 🔒 Diagnostics

Le diagnostic ne contient plus qu'un résumé de l'historique et masque les identifiants d'appareil (valeurs, clés, identifiants composites), y compris ceux qui apparaissaient en clair auparavant.

## [4.5.0] - 2026-12-13

### ✨ Nouveauté — Intelligent Octopus : capteur « Smart-charge en cours »

Un nouveau capteur binaire **Smart-charge en cours** (un par véhicule) est `on` tant qu'une fenêtre de recharge **pilotée** (`SMART`) annoncée par Octopus couvre l'instant présent. Le statut `SMART_CONTROL_IN_PROGRESS` seul ne l'allume jamais (Octopus l'emploie aussi pour une recharge simplement programmée) : il est exposé dans l'attribut `smart_control_hint`. Une recharge rapide (`BOOSTING`, fenêtre `BOOST`), un essai (`TEST`) ou une suspension du contrôle intelligent le laissent à `off`. Attributs : `current_start`, `current_end`, `next_start`, `smart_control_hint`, `is_suspended`, `planned_fetched_at`.

Limite assumée : un dispatch lancé sans avoir été annoncé n'est pas détecté en temps réel.

### 🔧 Amélioration — Fenêtres planifiées enrichies et mémorisées

- La requête `flexPlannedDispatches` demande aussi `type` et `energyAddedKwh` ; `dispatches_json` du capteur « Fenêtres de charge » expose `type` et `energy_added_kwh` (les clés existantes ne changent pas).
- Une réponse en erreur (`errors`, `data` absent, champ `null`) n'est plus lue comme « aucune fenêtre » : les fenêtres précédentes du véhicule sont conservées et le cycle de rafraîchissement n'échoue pas pour cette raison. Seule une réponse exploitable, y compris une liste vide, les remplace.
- Le capteur binaire devient `unavailable` quand la dernière réponse exploitable date de plus de 60 min (ou n'existe pas encore depuis le démarrage).

## [4.4.0] - 2026-12-09

### 🐛 Correction — API bloquée par CloudFront/WAF (HTTP 403, issues [#105](https://github.com/domodom30/ha-octopus-french/issues/105), [#106](https://github.com/domodom30/ha-octopus-french/issues/106))

L'intégration utilise désormais une **session HTTP dédiée** (créée au démarrage, libérée au déchargement) et s'identifie avec un `User-Agent` explicite `ha-octopus-french/<version>`. Un HTTP 403 provenant de CloudFront/WAF est distingué des autres erreurs : il n'est pas rejoué, crée un ticket **Réparations** « API Octopus Energy bloquée » (effacé au premier rafraîchissement réussi) et le formulaire de connexion affiche une erreur dédiée.

### ✨ Nouveauté — Suivi du quota de l'API et `Retry-After`

Le budget de points Kraken (`rateLimitInfo`) est relevé au plus tous les 6 cycles de rafraîchissement ; s'il reste moins de 10 % de points ou que l'API bloque le compte, les rafraîchissements sont suspendus jusqu'à la fin du délai annoncé en conservant les dernières données. Le `Retry-After` d'une réponse 429 est respecté (attente en ligne s'il est court, sinon pause).

### ✨ Nouveauté — Capteurs dérivés (diagnostic, désactivés par défaut) (issues [#103](https://github.com/domodom30/ha-octopus-french/issues/103), [#104](https://github.com/domodom30/ha-octopus-french/issues/104))

- **Part des heures creuses (mois)** : % de la consommation du mois en heures creuses (HP/HC, deux saisons, Tempo), avec la consommation HP/HC en attributs.
- **Coût total mensuel** : coût de la consommation du mois + abonnement (tous contrats).

Ils sont calculés à partir des données du coordinator, sans appel API supplémentaire.

## [4.3.1] - 2026-11-10

### ✨ Nouveauté — Électricité : capteur « Tarif en cours » pour les contrats HP/HC (issue [#100](https://github.com/domodom30/ha-octopus-french/issues/100), [#101](https://github.com/domodom30/ha-octopus-french/pull/101))

Les contrats HP/HC et HP/HC deux saisons gagnent un capteur de diagnostic **Tarif en cours** (€/kWh), qui bascule automatiquement entre heures pleines et heures creuses, et entre été et hiver le cas échéant, sur le modèle du tarif en cours OctoTempo. Les attributs indiquent la période active (`period_type`), la source des horaires HC (`hc_source`) et le PRM. Sans horaires HC connus, le capteur n'affiche pas de tarif.

Désactivé par défaut, il est à activer dans **Paramètres → Entités** quand l'installation n'expose qu'une seule entité de consommation réseau combinée (ZLinky TIC par exemple) : il se sélectionne alors comme « Entité avec le prix actuel » dans le suivi des coûts du tableau de bord Énergie. Avec deux entités de consommation séparées HP / HC, `rate_peak_hours` et `rate_off_peak_hours` restent préférables. Merci à [@lboue](https://github.com/lboue) pour le correctif.

### 🐛 Correction — Fin de plage d'heures creuses comptée en heures creuses

La minute de fin d'une plage HC était considérée comme creuse : pour une plage 22:00 – 06:00, le capteur **Heures creuses actives** et le tarif en cours OctoTempo restaient en heures creuses jusqu'à 06:00 inclus. La fin de plage est désormais exclue, 06:00 relevant des heures pleines.

### 📝 Documentation

Le README présente un aperçu animé du tableau de bord ([#99](https://github.com/domodom30/ha-octopus-french/pull/99)).

## [4.3.0] - 2026-11-05

### ✨ Nouveauté — Gaz : Consommation annuelle de référence et zone tarifaire

L'appareil Compteur Gaz gagne deux capteurs de diagnostic :

- **Consommation annuelle de référence** : la CAR du PCE (kWh) fixée par GRDF, qui sert de base aux estimations et au calcul de l'abonnement. L'attribut `next_annual_consumption` indique la prochaine CAR estimée, quand l'API la fournit.
- **Zone tarifaire** : le niveau de prix du PCE (1 à 6), qui dépend de la commune desservie et détermine le tarif d'acheminement. L'attribut `tariff_option` indique l'option tarifaire d'acheminement (T1, T2, T3, T4, TP).

La CAR restait déjà disponible dans l'attribut `annual_consumption` du capteur Contrat, qui n'est pas modifié.

## [4.2.0] - 2026-10-30

### ✨ Nouveauté — Offre Fan Club : réduction éolienne locale (issue [#95](https://github.com/domodom30/ha-octopus-french/issues/95))

Les clients de l'offre **Octopus Fan Club** disposent d'un nouveau capteur **Réduction Fan Club** sur l'appareil Compte : il affiche la réduction en cours (0 %, 20 % ou 50 %) accordée selon la production du parc éolien local, de quoi déclencher recharge du véhicule, chauffe-eau ou lave-linge dès que la réduction s'active. Les attributs indiquent le parc à l'origine de la réduction (`discount_source`), le début de la demi-heure en cours, la prochaine réduction différente prévue (`next_discount`, `next_discount_start`) et la prévision complète (`forecast`). La réduction est rafraîchie toutes les 15 minutes, ainsi que par le service `octopus_french.force_update`, et figure dans le diagnostic.

Le capteur n'est créé que si l'offre est active : un compte sans Fan Club ne voit aucun changement. Un compte rattaché à plusieurs parcs obtient un capteur par parc. Si l'API Fan Club ne répond pas au démarrage, l'intégration se charge normalement et le capteur revient au prochain rechargement. Merci à [@sam44850](https://github.com/sam44850) pour la demande et la structure des données.

## [4.1.13] - 2026-10-25

### 🐛 Correction — Option « Ballon » : plages HC été et hiver cumulées (issue [#94](https://github.com/domodom30/ha-octopus-french/issues/94))

Sur les contrats HP/HC « À fond les ballons », le calendrier Octopus décrit les heures creuses par période (`Du 01/11 au 31/03 : de 22h00 à 06h00 - Du 01/04 au 31/10 : de 01h00 à 06h00 et de 12h00 à 15h00`). Le capteur **Heures creuses actives** retenait les plages des deux saisons à la fois (16 h au lieu de 8 h) : il passait à `on` dès 22:00 en été, et le serait aussi resté de 12:00 à 15:00 en hiver. Seules les plages de la période couvrant la date du jour sont désormais retenues. Les descriptions sans période datée (HP/HC classique, Tempo, deux saisons) ne sont pas affectées. Merci à [@traplettip](https://github.com/traplettip) pour le signalement et l'analyse.

### 🛠️ Maintenance — Compatibilité Home Assistant 2026.10

Home Assistant 2026.10 déprécie le rattachement d'un appareil par `via_device`, supprimé en 2027.8 : les appareils véhicules Octopus Intelligent sont désormais rattachés au compte par `via_device_id`, ce qui supprime l'avertissement de dépréciation du journal. Le rattachement reste compatible avec la version minimale de Home Assistant prise en charge. Les tests tournent désormais sur Home Assistant 2026.10.2.

## [4.1.12] - 2026-10-23

### 🐛 Correction — Libellés OctoTempo « Heures pleines/creuses rouges » non reconnus (issue [#93](https://github.com/domodom30/ha-octopus-french/issues/93))

Sur les contrats OctoTempo, l'API Octopus renvoie désormais des libellés lisibles (`Heures pleines rouges`, `Heures creuses été`, `Heures pleines hiver`…) au lieu des codes `CONSUMPTION_OCTOFLEX_4_V4_HPP/HCP/HPE/HCE/HPHI/HCHI_…`. Les libellés des jours rouges n'étaient pas reconnus : leurs kWh n'alimentaient ni les cumuls du mois en cours, ni les statistiques du tableau de bord Énergie, et une réparation « label de consommation inconnu » était levée. Ils sont désormais rattachés aux registres Tempo pointe, au singulier comme au pluriel.

Plus discret, les libellés été et hiver étaient bien reconnus depuis la 4.1.9, mais rangés dans les séries des contrats HP/HC deux saisons : sur un contrat Tempo, les capteurs et statistiques Tempo Été / Hiver restaient à 0, tandis que des statistiques `…_summer_*` / `…_winter_*` étaient créées à tort. Le libellé seul étant ambigu (« Heures pleines été » existe aussi en deux saisons), le type de contrat du compteur décide désormais du rangement. Les contrats HP/HC deux saisons ne sont pas affectés.

Pour combler les jours déjà importés, lancer le service **Recalculer les statistiques** depuis le 14/10/2026. Les statistiques `…_summer_*` / `…_winter_*` créées sur un compteur Tempo peuvent être supprimées depuis **Outils de développement → Statistiques**. Merci à [@DroidXAcee](https://github.com/DroidXAcee) et [@AlexandreVng](https://github.com/AlexandreVng) pour le signalement.

## [4.1.11] - 2026-10-20

### 🐛 Correction — Libellés « Heures Pleines/Creuses Basses/Hautes » non reconnus ([#92](https://github.com/domodom30/ha-octopus-french/pull/92))

Sur les contrats HP/HC deux saisons, l'API Octopus renvoie désormais des libellés lisibles (`Heures Creuses Basses`, `Heures Pleines Hautes`…) au lieu des codes `CONSUMPTION_HPHC_2_SAISONS_HPB/HCB/HPH/HCH`. Ces libellés n'étaient pas reconnus : leurs kWh n'alimentaient ni les cumuls du mois en cours, ni les statistiques du tableau de bord Énergie, et une réparation « label de consommation inconnu » était levée. « Basses » est désormais rattaché à la saison basse (été) et « Hautes » à la saison haute (hiver). Pour combler les jours déjà importés, lancer le service **Recalculer les statistiques**. Merci à [@interxis](https://github.com/interxis) pour le correctif.

## [4.1.10] - 2026-10-18

### 🐛 Correction — Capteurs « Facture électricité » et « Facture gaz » bloqués à 0 €

Ces capteurs affichaient la part restant à payer de la dernière facture (`customerAmount`). Celle-ci tombe à 0 dès que le prélèvement est passé, si bien qu'ils restaient presque toujours à 0 €. Ils affichent désormais le montant total de la facture (`totalAmount`). Le reste à payer est toujours disponible dans l'attribut `customer_amount`.

## [4.1.9] - 2026-10-14

### 🐛 Correction — Libellés de consommation « Heures creuses » / « Heures Pleines » non reconnus

Depuis fin septembre 2026, l'API Octopus renvoie pour certains comptes HP/HC des libellés lisibles (`Heures creuses`, `Heures Pleines`) au lieu des codes `HEURES_CREUSES` / `CONSUMPTION_…_HC_…`. Ces libellés n'étaient pas reconnus : leurs kWh n'alimentaient ni les cumuls du mois en cours, ni les statistiques du tableau de bord Énergie, et une réparation « label de consommation inconnu » était levée. Les libellés sont désormais rapprochés de leur forme canonique sans tenir compte de la casse, des espaces ni des accents. Pour combler les jours déjà importés, lancer le service **Recalculer les statistiques**.

## [4.1.8] - 2026-09-30

### 🐛 Correction — Label de consommation Effacement BASE non reconnu (issue [#85](https://github.com/domodom30/ha-octopus-french/issues/85))

Les offres Effacement BASE publient des labels `CONSUMPTION_EFFACEMENT_BASE_1_BASE_…` dont la classe temporelle `BASE` n'était pas reconnue, seuls `HP` et `HC` l'étant. Leurs valeurs n'alimentaient ni les cumuls du mois en cours, ni les statistiques `energy_base` / `cost_base` du tableau de bord Énergie. Le segment `BASE` est désormais reconnu quelle que soit l'offre. Pour combler les jours déjà importés, lancer le service **Recalculer les statistiques**. Merci à [@lenny005](https://github.com/lenny005) pour le signalement.

### 🐛 Correction — Octopus Intelligent absent après une erreur au démarrage

Une erreur réseau ou une limite de requêtes de l'API Octopus au démarrage de Home Assistant désactivait Octopus Intelligent jusqu'au redémarrage suivant : aucune entité du véhicule n'était créée et rien ne l'indiquait hors du journal en mode debug. Home Assistant réessaie désormais la configuration de l'intégration jusqu'à ce que l'API réponde. Un compte sans appareil Intelligent n'est pas concerné.

### 🛠️ Maintenance — PyJWT retiré du manifest

PyJWT est déjà fourni par Home Assistant, dont la validation (hassfest) refuse désormais qu'une intégration custom le déclare. Aucun effet sur le fonctionnement.

## [4.1.7] - 2026-09-28

### 🐛 Correction — Contrats HP/HC deux saisons : ni tarifs, ni coûts, ni index (issue [#85](https://github.com/domodom30/ha-octopus-french/issues/85))

Un contrat HP/HC deux saisons publie quatre classes temporelles, `HPB`/`HCB` en été et `HPH`/`HCH` en hiver, et des labels de consommation `CONSUMPTION_HPHC_2_SAISONS_…`. Aucun n'était reconnu : le type de contrat n'était pas détecté, si bien qu'aucun capteur de tarif ni de coût n'était créé et que les index étaient ignorés.

Ces contrats ont désormais leur propre type, `HPHC_2_SAISONS`, et des capteurs dédiés par saison et par période (consommation, coût, tarif), sans les capteurs HP/HC classiques qui resteraient à 0. Les quatre index sont conservés séparément. Les statistiques importées sont elles aussi séparées par saison : le registre de la saison inactive, publié à 0 par l'API, ne peut plus écraser la consommation réelle de la journée. Merci à [@interxis](https://github.com/interxis) pour le rapport et la proposition de correctif ([#86](https://github.com/domodom30/ha-octopus-french/pull/86)).

### 🐛 Correction — Derniers jours du mois perdus par les capteurs « mois en cours » (issue [#87](https://github.com/domodom30/ha-octopus-french/issues/87))

Les capteurs de consommation et de coût du mois en cours se remettaient à 0 à minuit le 1er, alors que les relevés Linky arrivent avec un à deux jours de retard. Les relevés des 30 et 31, reçus après la bascule, n'étaient comptés dans aucun mois : le capteur restait à 0 pendant deux jours, et l'historique de l'entité sous-estimait chaque mois de ses derniers jours (1,91 € sur le coût HP d'août constaté sur un compte réel). Les statistiques importées `octopus_french:*` n'étaient pas touchées.

Le mois affiché bascule désormais à l'arrivée du **premier relevé du nouveau mois** : d'ici là, le capteur continue de cumuler le mois précédent, et `last_reset` comme l'attribut `current_month` suivent ce mois. Pour cela, la récupération des relevés couvre le mois précédent en entier pendant la première semaine du mois. Les relevés sont aussi rattachés à leur mois dans le fuseau local, et non plus selon le décalage horaire fourni par l'API.

### 🐛 Correction — Couleur OctoTempo figée sur ROUGE (issue [#84](https://github.com/domodom30/ha-octopus-french/issues/84))

Un contrat OctoTempo expose six registres (`HPE`/`HCE`, `HPHI`/`HCHI`, `HPP`/`HCP`) et l'API renvoie une entrée par registre **pour une même journée**. L'intégration retenait la couleur de la première entrée reçue, sans vérifier si ce registre portait la moindre consommation : l'ordre de l'API décidait donc de la couleur, et restait le même à chaque rafraîchissement. Sur le compte du rapporteur, `HCP` ouvrait la liste — d'où un `ROUGE` permanent en plein mois d'août, alors que seuls les registres Été étaient consommés.

La couleur est désormais celle des registres qui portent réellement la consommation, sur la journée relevée la plus récente. Une journée sans consommation ne fige plus rien : la recherche remonte au jour précédent. Le capteur expose la date du relevé retenu, pour rendre visible le décalage de deux jours des relevés Enedis.

Deux défauts en découlaient et se corrigent d'eux-mêmes : le capteur **Tarif Tempo en cours** appliquait le prix Rouge au lieu du prix de la couleur réelle, et le capteur binaire **Heures Creuses** utilisait les plages du jour rouge au lieu de celles de la saison — il ignorait donc la plage méridienne de l'été (11h-17h). Merci à [@Lordero](https://github.com/Lordero) pour un rapport particulièrement détaillé.

### 🐛 Correction — Valeurs d'index prises sur le mauvais jour

La requête d'index ne demandait que 8 relevés, dimensionnement hérité des contrats Heures Pleines / Heures Creuses à deux registres. Sur un contrat OctoTempo à six registres, cela couvrait à peine une journée et le second jour arrivait toujours tronqué. La fenêtre passe à 60 relevés — dix jours en OctoTempo, le maximum accepté par l'API étant 100.

Les valeurs d'index exposées sont maintenant restreintes à la journée la plus récente. Elles étaient jusqu'ici écrasées par chaque relevé plus ancien de la fenêtre, si bien que la période affichée et les index affichés ne décrivaient pas le même jour.

### ✨ Amélioration — Couleur Tempo du lendemain enfin disponible (issue [#84](https://github.com/domodom30/ha-octopus-french/issues/84))

Le capteur **Couleur Tempo demain** était `unavailable` depuis toujours : il n'était alimenté que si un relevé portait la date du lendemain, or la source utilisée ne renvoie que des relevés passés. Le code correspondant ne pouvait pas s'exécuter.

La couleur se déduit désormais de la **saison**, lue dans les bornes du calendrier fournisseur (« Avril à octobre », « Novembre à mars ») : elle est donc connue pour n'importe quelle date, aujourd'hui comme demain. Les plages heures creuses différant entre l'été et l'hiver, cela suffit à anticiper leur changement.

**Les jours de pointe restent hors de portée.** Aucun champ de l'API Octopus n'expose la couleur d'une journée ni l'annonce du lendemain — vérifié par introspection du schéma, puis recoupé avec une seconde instance Kraken. Un jour de pointe n'est reconnu qu'a posteriori, quand son relevé journalier arrive, environ deux jours plus tard. `Couleur Tempo demain` ne vaut donc jamais ROUGE, et la mention « annonce RTE » du README, qui n'a jamais correspondu à rien, disparaît.

Les capteurs de couleur exposent deux nouveaux attributs : `source` (`season`, `measurements` ou `index`) et `reading_date`, pour savoir d'où vient la valeur affichée et à quelle date elle se rapporte.

### ✨ Amélioration — Couleur du jour tirée des relevés journaliers

La couleur venait de `electricityReading`, qui agrège des **périodes de facturation** pouvant couvrir un mois entier : un jour de pointe isolé y serait resté invisible, noyé dans la consommation du reste de la période. Les relevés journaliers portent, eux, la classe temporelle appliquée chaque jour ; ils servent maintenant à requalifier la couleur du jour en ROUGE. La reconnaissance ne dépend plus des identifiants de calendrier codés en dur, qui auraient cessé de fonctionner sans bruit sur une future version du calendrier OctoFlex.

### ✨ Amélioration — Recalculer les statistiques passées

Nos correctifs de consommation et de coût ne réparaient pas les statistiques déjà écrites : le cycle courant ne redemande que le mois en cours plus une semaine, si bien qu'une journée faussée le restait indéfiniment dans le tableau de bord Énergie.

Nouveau service **Recalculer les statistiques** : il redemande les relevés électriques depuis une date au choix et réécrit tout ce qui suit. Réservé aux administrateurs, puisqu'il réécrit l'historique. Le gaz n'est pas concerné, ses relevés étant déjà redemandés sur une année glissante à chaque rafraîchissement.

### ✨ Amélioration — Purger les statistiques orphelines

Un changement d'offre laisse derrière lui des séries que plus rien n'alimente : passer de BASE à OctoTempo fige `energy_base` et `cost_base`, qui restent proposées au tableau de bord Énergie sans plus jamais recevoir de valeur.

Nouveau service **Purger les statistiques orphelines**. Sans confirmation explicite, il se contente de lister : la suppression de statistiques est irréversible.

### ✨ Amélioration — Anomalies visibles dans « Réparations »

Deux situations n'étaient signalées qu'au journal, que personne ne lit, et remontaient ensuite en issue : les plages heures creuses retombées sur l'étiquette du compteur Linky alors que le contrat est Tempo, et un label de consommation non reconnu — dont les kilowattheures n'apparaissent alors nulle part. Elles deviennent des tickets de réparation, réévalués à chaque rafraîchissement et levés dès que la cause disparaît. L'identifiant du compteur y est haché : le registre des réparations est persisté sur disque et affiché dans l'interface.

### ✨ Amélioration — État des entités dans le diagnostic

Le diagnostic embarque désormais l'état et les attributs de chaque entité de l'intégration. Diagnostiquer une anomalie n'obligera plus à réclamer des copies d'écran ou des extraits de journal. Les identifiants de compteur y sont masqués par la même table de correspondance que le reste du fichier, y compris là où ils sont interpolés dans un `unique_id`.

Ces quatre mécanismes sont repris de [BottlecapDave/HomeAssistant-OctopusEnergy](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy) (licence MIT), dont l'intégration britannique les avait déjà éprouvés.

### 🛠️ Outils — Collecte OctoTempo anonymisée

Nouveau script `tools/octoflex.py` : en une commande, il rassemble le calendrier fournisseur, `offPeakValues`, les tarifs souscrits avec leurs classes temporelles, 90 relevés d'index et 60 jours de relevés quotidiens. Il affiche la couleur déduite jour par jour et écrit un JSON dont le PRM, le numéro de compte, l'adresse et l'e-mail sont remplacés par des jetons stables : le fichier peut être joint tel quel à une issue.

## [4.1.6] - 2026-08-26

### 🐛 Correction — Consommation et coût gaz bloqués à 0 (issue [#79](https://github.com/domodom30/ha-octopus-french/issues/79))

Les relevés gaz n'étaient demandés qu'à `property.measurements`. Cette source ne renvoie de mesures que pour les compteurs Gazpar qui en publient : ailleurs elle répond une liste vide, sans erreur, et la consommation comme le coût restaient à `0` — alors que le compteur, le contrat, l'abonnement et le tarif s'affichaient normalement, ce qui rendait le diagnostic trompeur. La requête `gasReading`, qui expose les relevés d'index de tous les compteurs, existait depuis la 1.6.0 mais n'était plus appelée depuis la 2.0.1.

Elle redevient la source de repli : quand `measurements` ne renvoie rien, les relevés d'index prennent le relais et leur consommation est répartie sur les jours de leur période. Une absence totale de relevé est désormais signalée au journal au lieu d'afficher un zéro silencieux, et l'attribut `source` des capteurs Consommation et Coût indique quelle source alimente la valeur. Merci à [@gregory-03](https://github.com/gregory-03).

### ✨ Amélioration — Statistiques gaz au jour le jour

Les relevés quotidiens des compteurs communicants sont maintenant collectés en plus des cumuls mensuels : la statistique `octopus_french:<PCE>_consumption` porte donc une courbe journalière au lieu d'un unique point au 1er du mois. Les compteurs sans relevé quotidien conservent une répartition calculée sur leurs périodes.

Les jours mesurés à 0 kWh sont conservés au lieu d'être écartés : ils laissaient autant de trous dans la courbe — 52 relevés ne donnaient que 41 points sur un mois et demi — et empêchaient l'import de recalculer ses sommes cumulées sur une série continue.

### ✨ Nouveau capteur — Dernier relevé gaz

Les relevés journaliers n'étaient lisibles que dans les statistiques long terme, sans entité pour les exposer. Le compteur Gazpar dispose maintenant d'un capteur **Dernier relevé**, équivalent de celui du Linky : valeur du dernier relevé réel, avec sa période, sa source (mesure quotidienne, relevé d'index ou cumul mensuel), son coût et, pour les relevés d'index, les index de début et de fin. La valeur affichée est toujours un relevé réel, jamais une moyenne.

Le README indique désormais quelle statistique choisir dans le tableau de bord Énergie pour obtenir une courbe journalière plutôt qu'un point par mois.

### 🚨 Correction — Statistiques gaz faussées au changement de granularité

Les relevés gaz n'étaient exposés que sous une seule granularité à la fois : les points déjà écrits sous l'ancienne restaient en base, la série n'était plus continue, et l'import prolongeait le cumul au lieu de le recalculer — en recomptant des périodes déjà importées. Sur un compte de test, la somme cumulée atteignait **67 402 kWh pour un compteur à 9 075 kWh/an**, avec un bond de 55 911 kWh sur un seul point. Le tableau de bord Énergie affichant des différences de somme, ce pic écrasait les consommations réelles, qui devenaient illisibles.

Les sources se superposent désormais du moins précis au plus précis — cumuls mensuels, relevés d'index, puis mesures quotidiennes qui remplacent l'estimation sur les jours qu'elles couvrent — et la série ne s'étend jamais au-delà de la dernière mesure connue. Continue, elle permet à l'import de recalculer ses sommes : **les bases déjà faussées se corrigent d'elles-mêmes au premier rafraîchissement**, sans intervention.

Deux défauts associés sont corrigés : le champ `endAt` n'était pas demandé à l'API, si bien qu'un cumul mensuel se retrouvait entièrement sur le 1er du mois au lieu d'être réparti ; et une erreur pendant l'import de l'électricité empêchait celui du gaz de démarrer.

### 🐛 Correction — Jours à 0 kWh écartés des statistiques électricité

Le même défaut que celui corrigé côté gaz existait sur l'électricité : un jour mesuré à 0 kWh — absence, coupure, véhicule non rechargé — était écarté de la série au lieu d'y figurer. Chaque zéro laissait donc un trou, et une série trouée fait basculer l'import sur son cumul incrémental au lieu de recalculer ses sommes : les valeurs déjà écrites, même fausses, n'étaient plus corrigées.

Les jours à 0 sont désormais conservés, pour l'énergie comme pour le coût. La série redevenue continue, **les sommes déjà faussées se corrigent d'elles-mêmes au premier rafraîchissement**. Un relevé sans valeur, lui, reste écarté : c'est une absence de mesure, pas une mesure à zéro.

### 🐛 Correction — Faux avertissement de label non reconnu sur les comptes Tempo

L'avertissement introduit en 4.1.5 pour signaler un label de consommation inconnu se déclenchait aussi sur les labels Tempo courts (`TEMPO_ETE_HP`, `TEMPO_ROUGE_HC`, …), alors qu'ils sont bien pris en charge et alimentent les attributs du capteur *dernier relevé*. Le message invitait donc à signaler un label qui fonctionne, et jetait le doute sur des capteurs corrects.

Ces labels sont maintenant reconnus explicitement, et leur liste — jusqu'ici dupliquée entre la normalisation et les capteurs — est centralisée.

### 🔍 Journalisation de l'import des statistiques

L'import ne laissait qu'une ligne de succès. Il journalise maintenant, en `debug`, la série calculée (nombre de jours, période, total, tarif appliqué et détail des dix derniers jours), la stratégie retenue — réécriture complète ou cumul incrémental — et les sommes d'ancrage et finale. Les sorties silencieuses (passe déjà en cours, série vide) laissent également une trace.

```yaml
logger:
  logs:
    custom_components.octopus_french: debug
```

### 🐛 Correction — Comptes à plusieurs compteurs gaz

Seul le premier PCE était interrogé, alors que des entités étaient créées pour chacun : les compteurs suivants restaient à 0. Chaque PCE récupère désormais ses propres relevés et ses propres statistiques, sur sa propre propriété — comme l'électricité depuis la 4.0.1.

### 🔒 Diagnostics

Les identifiants de compteur (PRM, PCE) servaient de clés de dictionnaire et échappaient donc à l'anonymisation du fichier de diagnostic. Ils sont maintenant masqués.

---

## [4.1.5] - 2026-08-25

### 🐛 Correction — Électricité absente quand le distributeur déclare le compteur résilié (issue [#75](https://github.com/domodom30/ha-octopus-french/issues/75))

`distributorStatus` décrit le contrat d'accès distributeur (Enedis), pas le contrat de fourniture : il reste à `RESIL` après un changement de fournisseur ou un déménagement, alors que le compteur est bel et bien alimenté et sous contrat. Tout point de livraison marqué `RESIL` était pourtant écarté, faisant disparaître **l'intégralité des entités électricité** de comptes actifs — sur un compte électricité + gaz, seul le gaz remontait.

Un `RESIL` n'est désormais retenu que s'il est confirmé par un `poweredStatus` à `LIMI` (puissance limitée). Le filtre était appliqué à deux endroits — points de livraison et registres comptables — les deux sont corrigés et la règle est centralisée en un seul point. Merci à [@Payou6994](https://github.com/Payou6994).

### 🐛 Correction — Cumul mensuel HP/HC bloqué à 0 (issue [#70](https://github.com/domodom30/ha-octopus-french/issues/70))

Le nom de l'offre est interpolé dans le label de consommation renvoyé par l'API (`CONSUMPTION_<OFFRE>_HP_…`). Le mappage ne reconnaissait que l'offre Effacement : sur toute autre offre, les cumuls mensuels restaient à 0 alors que les relevés étaient correctement collectés — `readings_count` juste et capteur « dernier relevé » fonctionnel, ce qui rendait le diagnostic difficile.

Le segment `HP` / `HC` est maintenant reconnu quelle que soit l'offre ; les labels OctoTempo conservent leur traitement propre. Un label non reconnu est désormais signalé au journal au lieu de laisser silencieusement un cumul à zéro. Merci à [@Maxxouille44](https://github.com/Maxxouille44).

### 🐛 Correction — Heure et charge cibles identiques sur plusieurs véhicules (issue [#77](https://github.com/domodom30/ha-octopus-french/issues/77))

Les préférences de recharge étaient lues via `vehicleChargingPreferences`, qui ne renvoie qu'un seul jeu **par compte**, alors que leur écriture se fait bien par appareil. Avec deux véhicules, l'heure cible et la charge cible affichées étaient donc les mêmes pour les deux.

Elles proviennent maintenant du champ `preferences` de chaque appareil — un créneau par jour, converti en cibles semaine et week-end. Les comptes dont les appareils n'exposent pas de créneaux conservent les préférences du compte. Merci à [@Vincenzoz59](https://github.com/Vincenzoz59).

---

## [4.1.4] - 2026-08-03

### 🚨 Correction bloquante — Plus aucune donnée récupérée en 4.1.3

La 4.1.3 demandait le champ `temporalClass` sur le nœud `consumptionRates`, où il n'existe pas. L'API rejetait **toute** la requête `getAccountData` :

```
HTTP 400 — Cannot query field 'temporalClass' on type 'SupplyConsumptionRateType'
```

Comptes, contrats, tarifs et points de livraison devenaient inaccessibles. Le champ est retiré, un commentaire de garde-fou est posé dans la requête et un test dédié empêche sa réintroduction — la même régression était déjà survenue en 3.3.0, corrigée en 3.3.1.

### 🐛 Correction — Inversion des tarifs Tempo Hiver HP / Rouge HC (issue [#37](https://github.com/domodom30/ha-octopus-french/issues/37))

Le correctif annoncé en 3.2.7 était **inopérant depuis son annulation en 3.3.1** : le bloc `temporalClass` ayant été retiré de `consumptionRates` pour lever le HTTP 400, le mapping des taux reposait depuis lors uniquement sur le tri par ordre de prix — juste tant que la grille conserve l'ordre `ete_hc < hiver_hc < rouge_hc < ete_hp < hiver_hp < rouge_hp`, faux dès qu'elle en dévie.

Le mapping par code est désormais réellement emprunté : les taux sont lus via `energySupplyRate.rates`, le seul champ dont les membres électricité (`ElectricitySupplyConsumptionRateType`) exposent `temporalClass`. Le tri par ordre de prix ne sert plus que de secours pour les comptes qui ne renvoient aucun code. Merci à [@harty911](https://github.com/harty911).

### ✨ Plages heures creuses OctoTempo lues sur l'API (issue [#68](https://github.com/domodom30/ha-octopus-french/issues/68))

Les horaires HC proviennent maintenant de `providerCalendar.temporalClasses[].description`, qui expose **une plage par classe temporelle** — donc par couleur sur un contrat OctoTempo (`HCE` / `HCHI` / `HCP`). Cela remplace les plages codées en dur introduites en 4.1.3, qui supposaient une souscription particulière et donnaient un état HC/HP faux pour toute autre.

Les sources sont désormais hiérarchisées et traçables :

1. `contract` — créneaux horaires du taux souscrit
2. `calendar` — description de la classe temporelle du calendrier fournisseur
3. `linky` — `offPeakLabel` du compteur, qui ne connaît qu'un seul jeu de plages
4. `none` — aucune plage exploitable, l'entité reste indisponible

Un nouvel attribut `hc_source` sur le binaire « Heures creuses actives » et sur le capteur « Tarif Tempo en cours » indique laquelle a été retenue. Un contrat Tempo contraint de se rabattre sur `offPeakLabel` le signale désormais au journal au lieu de le faire silencieusement. Merci à [@gaby49100](https://github.com/gaby49100).

---

## [4.1.3] - 2026-08-02

### 🐛 Corrections

Fix : [68](https://github.com/domodom30/ha-octopus-french/issues/68)

> ⚠️ Version à ne pas utiliser : elle empêche toute récupération de données (voir 4.1.4).

---

## [4.1.2] - 2026-07-26

### ✨ Conformité HA — Catégories d'entités

Les entités Octopus Intelligent sont désormais rangées dans les sections standard de la fiche appareil :

- **Configuration** : Charge cible, Heure cible, Contrôle intelligent
- **Diagnostic** : Statut de charge, Fenêtres de charge

Elles n'encombrent plus la vue principale ni les dashboards auto-générés. « Recharge rapide » reste en contrôle principal.

---

## [4.1.1] - 2026-07-23

### 🐛 Corrections

- **Interrupteur « Recharge rapide » (boost)** : le switch est désormais rattaché à l'appareil du **véhicule Octopus Intelligent** (via `via_device`) au lieu d'apparaître comme entité isolée. Il est ainsi regroupé avec les autres entités du véhicule. Merci à [@jeremygovi](https://github.com/jeremygovi).

---

## [4.1.0] - 2026-07-23

### ✨ Nouveautés

- **Interrupteur « Contrôle intelligent » (Octopus Intelligent)** : un nouveau switch par véhicule permet de **suspendre ou rétablir le pilotage automatique Octopus**. Contrairement au boost, suspendre le contrôle intelligent n'entraîne pas de coût — cela empêche simplement Octopus d'interrompre une session de charge qu'il n'a pas planifiée. Merci à [@Mathieu-Pasco-Breillot](https://github.com/Mathieu-Pasco-Breillot) pour la proposition initiale de cette fonctionnalité (PR #58).

---

## [4.0.1] - 2026-07-23

### 🐛 Corrections

- **Comptes multi-Linky (issue #56)** : sur un compte à plusieurs contrats/logements, les relevés de consommation sont désormais récupérés sur la **bonne propriété** pour chaque point de livraison. Les données ne sont plus mélangées ni dupliquées entre les deux compteurs.
- **Recharge Intelligent / charge cible (issue #55)** : la mutation `setDevicePreferences` déclarait des types GraphQL erronés (`String!`/`Int!`), rejetés par l'API (HTTP 400) et masqués en « endpoint injoignable ». Les types corrects (`ID!`/`Time!`/`Decimal!`) sont désormais utilisés — la charge cible, l'heure cible et la recharge rapide refonctionnent.

---

## [4.0.0] - 2026-07-22

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)

Version majeure : audit complet de l'intégration (fiabilité, authentification, statistiques). Aucune migration nécessaire — identifiants d'entités et de statistiques inchangés.

### 🐛 Corrections

- **OctoTempo** : les capteurs Contrat / Abonnement / Puissance souscrite étaient créés en double à chaque démarrage (collision d'`unique_id` dans les logs).
- **Ré-authentification** : des identifiants invalides au chargement déclenchent désormais le flux de reauth, au lieu de réessayer indéfiniment.
- **Comptes multiples** : si le compte configuré n'existe plus côté Octopus, le setup échoue explicitement au lieu de basculer en silence sur un autre compte.
- **Couleur Tempo de demain** : calculée en date locale (plus de décalage possible en soirée).
- Cohérence des identifiants de compteurs (PRM) entre toutes les plateformes ; le capteur HC et les attributs de contrat ne peuvent plus se retrouver orphelins.

### 🔐 Authentification & rate-limit Kraken

- Le **refresh token est conservé entre les redémarrages** de Home Assistant : plus de login e-mail/mot de passe complet à chaque restart, principale cause du rate-limit `KT-CT-1199`.
- Polling Octopus Intelligent ramené de 1 à **5 minutes**, requêtes parallélisées.

### 📊 Statistiques & coûts

- **Import des statistiques centralisé** : une seule passe par cycle au lieu d'une tâche par capteur — moins de charge sur le recorder, comportement identique (idempotence, réparation des sommes corrompues).
- **Coûts électricité** : utilisation des montants réels de l'API (`costInclTax`) — les coûts historiques restent exacts après un changement de tarif ; repli sur kWh × tarif si absent.

### 🔧 Interne

- `recorder` déclaré comme dépendance dans le manifest.
- Retries HTTP limités aux erreurs transitoires (5xx/429) ; pagination API plafonnée.
- `octopus_french.force_update` rafraîchit aussi les données Intelligent.
- Traductions et `services.yaml` nettoyés.

---

## [3.4.0] - 2026-07-22

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)

### ✨ Conformité HA — Noms d'entités normalisés

Les libellés des capteurs suivent désormais les conventions Home Assistant :

- **Sentence case** : « Jours Été HP » → « Consommation été HP », « Tarif Rouge HP » → « Tarif rouge HP ».
- **Suppression du suffixe non standard `/ mois en cours`** sur tous les capteurs concernés (la période reste disponible via les attributs).
- **énergie / coût** : `energy_peak_hours` et `cost_peak_hours` affichaient le même libellé (« HP / mois en cours ») ; ils deviennent « Consommation HP » et « Coût HP ».
- Abréviation « Conso » remplacée par « Consommation ».
- `en.json` complété (clés `tempo_color_tomorrow` et `tempo_current_rate` manquantes).


### 🔧 Uniformisation des `unique_id` Intelligent

Les entités Octopus Intelligent (véhicule) utilisaient un `unique_id` sans `DOMAIN`. Elles sont désormais préfixées de manière cohérente, avec une **migration automatique du registre** : l'historique et les personnalisations des entités existantes sont conservés.

---

## [3.3.5] - 2026-07-22

### 🐛 Correction — Conflit de dépendance

Rétablissement de `PyJWT==2.10.1`.

### 🐛 Correction — OctoTempo : plantage sur `periodStartAt: null` (issue #57)

Une entrée d'index provisoire renvoyée avec `periodStartAt: null` provoquait `'NoneType' object is not subscriptable` et faisait échouer le fetch initial pour les utilisateurs OctoTempo.

### 🐛 Correction — Comptes multi-Linky : données du mauvais contrat

Un compte à 2+ points de livraison ne récupérait que le premier PRM ; toutes les entités lisaient le même bloc. Les relevés et l'index sont désormais récupérés et stockés **par PRM** (`electricity_by_prm`).

---

## [3.3.4] - 2026-07-14

Corrections des deux problèmes remontés dans l'issue #51 (« Invalid credentials & no attribute 'get' »).

### 🔐 Correction — « Invalid credentials » alors que les identifiants sont bons

À chaque erreur d'autorisation, l'intégration refaisait un **login e-mail/mot de passe complet**. Répétés, ces logins déclenchent le rate-limit dynamique de Kraken (`KT-CT-1199`), qui finit par refuser le login lui-même — l'intégration interprétait alors ce refus comme des identifiants invalides et demandait une ré-authentification, en pure perte.

- Le token d'accès (60 min) est désormais renouvelé via le **refresh token** (7 j), sans renvoyer le mot de passe. Le login complet n'est refait que si le refresh échoue ou expire.
- Le rate-limit est détecté et traité comme une erreur **temporaire** : Home Assistant patiente et réessaie, au lieu d'afficher « Authentication failed - invalid credentials ».

---

## [3.3.3] - 2026-07-09

Cette version est une **mise en conformité aux standards Home Assistant** accompagnée de deux corrections côté utilisateur (comptes multiples et capteur de contrat).

### 🐛 Correction — Comptes multiples : mauvais compte associé / second compte impossible

Lors de l'ajout d'un compte quand le login Octopus en expose plusieurs, l'`unique_id` de l'intégration était toujours figé sur le **premier** compte de la liste, avant même le choix de l'utilisateur. Conséquences : l'entrée créée pour le compte B portait l'identifiant du compte A, et il devenait **impossible d'ajouter un second compte** (abandon « déjà configuré »).

- L'`unique_id` est désormais fixé sur le compte **réellement sélectionné**, au moment de créer l'entrée (`config_flow.py`).

### 🐛 Correction — Capteur « contrat » affichant `EFFACEMENT_HPHC_2`

Sur certaines offres, le capteur de type de contrat affichait l'identifiant brut du calendrier fournisseur (ex. `EFFACEMENT_HPHC_2`) au lieu du type tarifaire normalisé.

- Normalisation vers `BASE` / `HPHC` / `TEMPO` ; l'identifiant brut reste disponible dans l'attribut `agreement` (`utils.py`, `sensors/electricity.py`).

### 🔧 Conformité Home Assistant

- **Reauth** : le flux de ré-authentification se déclenche désormais correctement en cas de token invalide (mapping `ConfigEntryAuthFailed`), au lieu de laisser des capteurs vides.
- **Erreurs de config flow** : identifiants erronés → `invalid_auth`, réseau indisponible → `cannot_connect` (plus de traceback dans les logs).
- **Actions véhicule Intelligent** (SOC cible, heure, boost) : remontée d'erreur propre via `HomeAssistantError` avec messages traduits, au lieu d'échecs silencieux.
- **Capteurs de tarif `€/kWh`** : retrait de la `device_class` monétaire invalide (supprime les avertissements HA sur l'unité).
- **Requêtes GraphQL** : passage par des variables typées plutôt que de l'interpolation de chaînes.
- Ajout du support **diagnostics** (téléchargement des diagnostics de l'entrée, données sensibles expurgées).
- Traductions ajoutées pour les étapes `account` et `reauth_confirm`.
- Journalisation alignée sur les conventions HA (les erreurs attendues ne polluent plus les logs en niveau `error`).

---

## [3.3.2] - 2026-07-03

### 🐛 Correction — Avertissement pour des classes temporelles non standard (issue #48)

Chez certains utilisateurs, l'API Octopus renvoie sur des `electricityReading` des valeurs de `calendarTempClass` non standard (ex. `'P1'` / `'P2'`) qui ne correspondent à **aucune classe tarifaire réelle** (un HP/HC normal renvoie `HP` / `HC`). Le journal se remplissait alors de messages `Code temporalClass inconnu … — mettez à jour _TEMPORAL_CLASS_TO_KEY`.

---

## [3.3.1] - 2026-07-01

Cette version corrige deux problèmes liés aux statistiques long-terme électricité alimentant le tableau de bord Énergie (issues #45 et #46).

### 🐛 Correction — Statistiques long-terme figées jusqu'au redémarrage (issue #45)

Les statistiques long-terme d'électricité (`octopus_french:<prm>_energy_*`, `_cost_*`) n'étaient importées **qu'une seule fois par session** puis figées : les relevés quotidiens publiés par Enedis avec 2-3 jours de retard n'étaient pris en compte qu'après un redémarrage de HA, un rechargement de l'intégration ou un changement de mois. Le tableau de bord Énergie restait bloqué sur le dernier relevé connu.

Cause : `_handle_coordinator_update` ne déclenchait l'import que tant que `_statistics_imported` était `False`, flag positionné à `True` dès le premier import. Le fichier `gas.py` portait la condition inversée, fragile pour la même raison.

- Suppression du verrou « one-shot » dans `electricity.py` et `gas.py` : l'import (déjà idempotent grâce à `get_last_statistics` + dédup par jour calendaire) tourne désormais à chaque cycle du coordinator.

### 🐛 Correction — Consommation journalière doublée/quadruplée dans le tableau de bord Énergie (issue #46)

Certains jours, la statistique externe `octopus_french:<prm>_energy_*` affichait une consommation doublée voire quadruplée, notamment après un « force refresh », et le doublement restait figé en permanence.

Cause (≤ 3.2.7) : la déduplication comparait des **chaînes ISO avec des fuseaux différents** (`_last_imported_date` rendu en UTC vs `startAt` en heure locale). Autour de minuit, `"2026-06-16T00:00:00+02:00" <= "2026-06-15T22:00:00+00:00"` est `False` alors que les deux désignent le même instant : le jour n'était pas ignoré et était ré-ajouté à chaque fenêtre chevauchante (mois courant + 7 jours), gonflant le cumul.

> Pour des barres corrompues plus anciennes que la fenêtre glissante (~37 jours), une purge ponctuelle via **Outils de développement → Statistiques** reste nécessaire ; le repeuplement se fait ensuite correctement.

---

## [3.2.7] - 2026-06-23

### 🐛 Correction — Inversion des tarifs Tempo Hiver HP / Rouge HC (issue #37)

Sur les comptes OctoTempo, les tarifs **Hiver HP** et **Rouge HC** étaient permutés (ex. Hiver HP affiché à `0,1575 €/kWh` au lieu de `0,1871`, et Rouge HC à `0,1871` au lieu de `0,1575`).

Cause : la requête `consumptionRates` ne demandait pas le champ `temporalClass`, si bien que le mapping fiable par code (`HPHI`→`tempo_hiver_hp`, `HCP`→`tempo_rouge_hc`) n'était jamais emprunté.

- Ajout du bloc `temporalClass { code label registerId }` à la requête `consumptionRates` dans `octopus_french.py`

---

## [3.2.6] - 2026-06-22

### 🐛 Correction — Labels Effacement HPHC

Certains comptes (offre Effacement HPHC) renvoient les labels de consommation sous la forme `CONSUMPTION_EFFACEMENT_HPHC_2_HP_*` / `..._HC_*` au lieu des `HEURES_PLEINES` / `HEURES_CREUSES` historiques. Le matching exact échouait silencieusement : capteurs HP/HC du mois en cours bloqués à `0.0`, `last_imported_date` jamais renseigné et aucune statistique importée.

- Ajout de `normalize_consumption_label()` dans `utils.py` qui remappe uniquement les labels Effacement explicites vers leur forme canonique HP/HC (les labels legacy, Tempo OctoFlex et `ABONNEMENT` restent inchangés).
- Normalisation appliquée à l'import des statistiques, au calcul du total mensuel et aux attributs du dernier relevé dans `electricity.py`.

---

## [3.2.5] - 2026-06-15

### 🔧 Corrections OctoTempo — Alignement sur les labels réels de l'API

#### 🏷️ Renommage des couleurs Tempo (BREAKING pour les entités existantes)

Les labels de consommation retournés par l'API Octopus suivent le format `CONSUMPTION_OCTOFLEX_4_V4_{code}_0.0_37.0`. La convention `BLEU/BLANC/ROUGE` était hypothétique ; les codes réels de l'API sont `ETE` (été), `HIVER` (hiver) et `ROUGE`.

- Toutes les clés de capteurs `_bleu_` / `_blanc_` sont renommées en `_ete_` / `_hiver_` :
  - `energy_tempo_bleu_hp/hc` → `energy_tempo_ete_hp/hc`
  - `energy_tempo_blanc_hp/hc` → `energy_tempo_hiver_hp/hc`
  - `cost_tempo_bleu_hp/hc` → `cost_tempo_ete_hp/hc`
  - `cost_tempo_blanc_hp/hc` → `cost_tempo_hiver_hp/hc`
  - `rate_tempo_bleu_hp/hc` → `rate_tempo_ete_hp/hc`
  - `rate_tempo_blanc_hp/hc` → `rate_tempo_hiver_hp/hc`
- Les labels de statistiques sont mis à jour vers le format `CONSUMPTION_OCTOFLEX_4_V4_*` (ex. `CONSUMPTION_OCTOFLEX_4_V4_HPE_0.0_37.0`)
- Les valeurs `tempo_color` / `tempo_color_tomorrow` passent de `BLEU`/`BLANC` à `ETE`/`HIVER`
- Les codes alternatifs legacy (`BLEU_HP`, `BLANC_HP`) sont également mappés vers les nouvelles clés

#### 🐛 Corrections

- **Dérivation de couleur Tempo depuis `temporalClass`** : la couleur ETE/HIVER/ROUGE est désormais extraite directement depuis le code (`HPE`→`ETE`, `HPHI`→`HIVER`, `HPP`→`ROUGE`) lors du parsing de l'index, sans dépendre du champ `calendarTempClass`
- Les couleurs legacy BLEU/BLANC reçues via `calendarTempClass` sont converties en ETE/HIVER avant stockage

> ⚠️ **Migration** : Les entités `energy_tempo_bleu_*` et `energy_tempo_blanc_*` créées par les versions précédentes deviendront orphelines. Supprimez-les manuellement dans **Paramètres → Appareils et services** ou via les outils de nettoyage des entités HA.

---

## [3.2.4] - 2026-06-13

### ✨ Nouveautés — Support complet OctoTempo

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)

#### 🟦 Nouveaux capteurs OctoTempo

- **Couleur Tempo de demain** (`tempo_color_tomorrow`) : couleur annoncée par RTE (~11h) pour anticiper les pics tarifaires ; capteur `unavailable` avant l'annonce
- **Tarif Tempo en cours** (`tempo_current_rate`) : affiche le €/kWh actif à l'instant (couleur du jour × période HC/HP), mis à jour chaque minute

#### 🐛 Corrections

- **Fix : statistiques des capteurs de coût OctoTempo** (`cost_tempo_bleu_hp`, etc.) : les statistiques n'étaient pas importées dans la base de données HA (condition codée en dur dans `_async_import_statistics`). La constante `_COST_TO_CONSUMPTION_LABEL` est maintenant partagée entre l'import de statistiques et le calcul mensuel.

#### 🔧 Améliorations

- **Capteur `latest_reading`** : les attributs exposent désormais le détail Tempo du dernier relevé (kWh par couleur-période et coût estimé, ex: `tempo_bleu_hp`, `cout_tempo_rouge_hc_euro`)
- **Capteur couleur du jour** : paramétré pour supporter indifféremment aujourd'hui et demain (un seul code, `is_tomorrow`)
- **Capteur binaire HC** : fonctionne maintenant pour les contrats Tempo (détection de la période HC via les plages horaires du contrat)

---

## [3.2.3] - 2026-06-08

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/A1V11ZZTPI)

### 🐛 Corrections

- Fix: `AttributeError` lors de l'ajout de l'intégration avec des credentials invalides & non capturée dans le config flow ([#41](https://github.com/domodom30/ha-octopus-french/issues/41))

---

## [3.2.2] - 2026-05-14

### 🐛 Corrections

- Fix: erreur d'authentification (réseau, API indisponible) traitée comme `UpdateFailed` → l'intégration réessaie automatiquement sans bloquer ni demander une reconfiguration
- Fix: message d'erreur dupliqué `Authentication failed: Authentication failed: invalid credentials` réduit à un seul préfixe
- Fix: log debug `First reading` déclenché pour chaque lecture au lieu d'une seule fois par cycle d'import de statistiques

---

## [3.2.0] - 2026-05-05

### ✨ Nouveautés

#### 🚗 Support complet Octopus Intelligent

> **Contributeur** : [@jeremygovi](https://github.com/jeremygovi) via [PR #31](https://github.com/domodom30/ha-octopus-french/pull/31)

- **Interrupteur Recharge Rapide** (`switch`) : Active/désactive la recharge immédiate (boost charge)
  - Gestion automatique des états (BOOSTING, SMART_CONTROL_IN_PROGRESS, etc.)
  - Attributs avec raisons de refus en cas d'échec (BC_DEVICE_DISCONNECTED, BC_DEVICE_FULLY_CHARGED, etc.)

- **Entité Number** : Cible SOC (State of Charge) pour la recharge
  - Plage : 0-100% par pas de 5%
  - Configuration séparée semaine/weekend

- **Entité Select** : Heure cible de recharge
  - Créneaux de 30 minutes (00:00 à 23:30)
  - Permet de définir l'heure de fin de charge souhaitée

- **Capteurs de monitoring** :
  - Statut du dispositif VE (SMART_CONTROL_CAPABLE, BOOSTING, etc.)
  - Cible SOC semaine/weekend
  - Heure cible semaine/weekend
  - Fenêtres de recharge planifiées (dispatches flex)

#### 🏗️ Architecture améliorée
- Nouveau coordinateur dédié (`OctopusIntelligentDataUpdateCoordinator`)
- Client API Intelligent séparé (`api/intelligent.py`)
- Support GraphQL pour l'API Kraken
- Création automatique d'appareils pour les véhicules électriques

### 🐛 Corrections
- Fix: GraphQL query date to retrieve dynamic tariffs instead of a static 2026 date
- Implement local calculation for monthly costs based on real consumption and active tariffs (fixing 0€ values)
- Add 'subscribed_power' sensor (kVA) with Apparent Power device class
- Adjust state classes for energy sensors (total_increasing) and monetary sensors (total) to fix Energy Dashboard compatibility and log errors
- Fix: long-term statistics for the 'pot_ledger' (cagnotte) sensor

### ⚙️ Technique
- Ajout dépendance `PyJWT==2.10.1` pour authentification Kraken API
- Structure modulaire avec support multi-plateformes (binary_sensor, number, select, sensor, switch)
- Gestion robuste des erreurs avec codes de refus spécifiques

---

## [3.0.2] - 2026-05-03

### 🐛 Bug Fixes
- Fix: GraphQL query date to retrieve dynamic tariffs instead of a static 2026 date
- Implement local calculation for monthly costs based on real consumption and active tariffs (fixing 0€ values)
- Add 'subscribed_power' sensor (kVA) with Apparent Power device class
- Adjust state classes for energy sensors (total_increasing) and monetary sensors (total) to fix Energy Dashboard compatibility and log errors
- Add 'pyjwt' requirement in manifest.json for Kraken API authentication
- Fix: long-term statistics for the 'pot_ledger' (cagnotte) sensor

## [3.0.1] - 2026-02-23

### 🐛 Bug Fixes
- Fix: state_class": SensorStateClass.TOTAL_INCREASING

---
