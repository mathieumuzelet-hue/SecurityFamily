<p align="center">
  <img src="docs/assets/logo.png" alt="Shelter Finder" width="340"/>
</p>

<p align="center">
  <a href="https://github.com/mathieumuzelet-hue/SecurityFamily/actions/workflows/tests.yml"><img src="https://github.com/mathieumuzelet-hue/SecurityFamily/actions/workflows/tests.yml/badge.svg" alt="Tests"/></a>
  <a href="https://github.com/mathieumuzelet-hue/SecurityFamily/actions/workflows/hacs.yml"><img src="https://github.com/mathieumuzelet-hue/SecurityFamily/actions/workflows/hacs.yml/badge.svg" alt="HACS"/></a>
  <a href="https://github.com/mathieumuzelet-hue/SecurityFamily/releases"><img src="https://img.shields.io/github/v/release/mathieumuzelet-hue/SecurityFamily" alt="Release"/></a>
</p>

---

## Français

**Shelter Finder** est une intégration Home Assistant qui localise les abris proches de chaque membre du foyer et les guide vers le plus sûr en cas d'urgence (tempête, séisme, attaque, inondation, risque nucléaire/chimique, conflit armé).

L'intégration combine la cartographie ouverte (OpenStreetMap via Overpass), un routage piéton réel (OSRM) et la vigilance officielle de Météo-France pour fournir, pour chaque personne, un capteur « meilleur abri » à jour en temps réel, avec distance et temps de marche.

Elle peut être déclenchée manuellement, via webhook externe, ou automatiquement par la vigilance Météo-France (clé d'API gratuite nécessaire).

> **⚠️ Versions 0.6.0 à 0.6.5 : les alertes automatiques ne fonctionnaient pas.** L'adresse Météo-France utilisée n'existe plus, la source Géorisques ne donne pas d'alertes, et le filtre de distance écartait presque tous les foyers, le tout sans aucun message d'erreur. Mettez à jour en 0.6.6 **et saisissez une clé Météo-France** ([mode d'emploi](#alertes-automatiques-météo-france)), sinon aucune alerte automatique ne sera reçue.
>
> Cette intégration est une aide. Elle ne remplace pas les alertes officielles (FR-Alert, sirènes, consignes des autorités).

> **⚠️ Jusqu'à la version 0.6.6, les boutons et le webhook n'envoyaient rien** : ni notification, ni annonce vocale. Mettez à jour en 0.6.7, puis lancez un exercice pour vérifier que chaque téléphone le reçoit ([mode d'emploi](#notifications-dalerte)).

## English

**Shelter Finder** is a Home Assistant custom integration that locates nearby shelters for every household member and guides them to the safest one during emergencies (storm, earthquake, attack, flood, nuclear/chemical, armed conflict).

It combines open mapping (OpenStreetMap via Overpass), real pedestrian routing (OSRM), and the official Météo-France weather warnings to provide a per-person "best shelter" sensor kept live with distance and walking time.

Alerts can be fired manually, via an external webhook, or automatically by the Météo-France warnings (free API key required).

> **⚠️ Versions 0.6.0 to 0.6.5: automatic alerts did not work.** The Météo-France address they used no longer exists, the Géorisques source does not provide alerts, and the distance filter excluded almost every home, all without any error message. Update to 0.6.6 **and enter a Météo-France key** ([how to](#automatic-alerts-météo-france)), otherwise no automatic alert will be received.
>
> This integration is a help. It does not replace official alerts (FR-Alert, sirens, instructions from the authorities).

> **⚠️ Up to version 0.6.6, the buttons and the webhook sent nothing**: no notification, no voice announcement. Update to 0.6.7, then run a drill to check that every phone receives it ([how to](#alert-notifications)).

---

## Version highlights

### v0.6.9

- **Fond de carte réparé** : celui de Home Assistant (2026.10 ou plus récent), sinon le Plan IGN, ou le fournisseur de votre choix ([détails](#fond-de-carte)).
- **Itinéraires réels plus sobres** : une seule demande par personne au serveur d'itinéraires, au plus une par seconde vers les serveurs publics, et jamais de position dans le journal.
- **Vue de départ lisible** : la carte s'ouvre sur vous ou sur le domicile, avec un bouton pour voir chaque personne ou tout le monde.
- _Repaired map background (Home Assistant's own, else Plan IGN, or your own provider), a readable first view with a button for each person, and far fewer requests to the route server._

### v0.6.8

- **Options plus simples** : un menu de quatre pages enregistrées séparément, avec des libellés clairs, en français et en anglais.
- **Clé Météo-France vérifiée** dès l'enregistrement : une clé refusée est signalée tout de suite.
- **Démarrage sans attendre la liste des abris** : si les serveurs Overpass sont lents ou en panne, les alertes fonctionnent quand même et la liste arrive plus tard.
- _Simpler options: a menu of four pages saved separately, plain wording, and a Météo-France key checked when saved. The integration starts, and alerts work, even when Overpass is down._

### v0.6.7

- **Chaîne d'alerte réparée** : service, boutons, webhook et Météo-France envoient tous les notifications et l'annonce vocale.
- **Tout le monde est prévenu**, même sans position ou sans abri connu.
- **« Je suis à l'abri »** fonctionne, et les personnes qui n'ont pas confirmé sont relancées.
- **Mode silencieux** : les vraies alertes passent outre si le téléphone l'autorise, jamais les exercices.
- _Repaired alert chain: every trigger notifies everyone, working "I'm safe" button, reminders, critical notifications._

### v0.6.6

- **Alertes automatiques réparées** : API officielle Météo-France (clé gratuite à saisir dans les options), correspondance par département, déclenchement seulement quand la vigilance est en vigueur.
- **Pannes visibles** : capteur `binary_sensor.alert_source_problem` et message dans Réparations. Une panne n'annule plus une alerte en cours.
- **Géorisques retiré** : cette source liste les risques permanents d'une commune, pas des alertes.
- **Trajets à pied** : le serveur public utilisé renvoyait des trajets en voiture ; il est remplacé par un vrai serveur piéton.
- _Automatic alerts repaired (official Météo-France API, free key required), visible source failures, Géorisques removed, real walking routes._

### [v0.6.5](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.5) — 2026-04-14

- **6 boutons drill** au lieu d'un seul — un bouton par type de menace (`button.drill_alert_exercice` (tempête), `button.drill_alert_earthquake_exercice`, `button.drill_alert_attack_exercice`, `button.drill_alert_armed_conflict_exercice`, `button.drill_alert_flood_exercice`, `button.drill_alert_nuclear_chemical_exercice`). Permet de tester n'importe quel scénario depuis le dashboard.
- Cleanup interne : multi-entry safety, helpers DRY (`_geo`, `parse_iso8601` partagés), TTS choisit la personne la plus proche, annonce vocale non-bloquante, log des exceptions au shutdown.
- _Six drill buttons (one per threat), internal cleanup, multi-entry safe, DRY helpers._

### [v0.6.4](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.4) — 2026-04-14

- **Nouveau type d'abri : `police`** (OSM `amenity=police`). Scoring élevé en **attaque (9/10)** — personnel armé, bâtiment solide, communications. Score modéré en conflit armé (6/10, cible potentielle). Standard ailleurs.
- _New `police` shelter type, high attack priority._

### [v0.6.3](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.3) — 2026-04-14

- **Fix safety-critical : cut-off distance par personne avant ranking.** Un métro à 22 km ne pouvait plus battre une mairie à 500 m sous prétexte d'un meilleur type. Filtre strict à `search_radius × 1.5`, élargi à `× 3` si < 3 candidats.
- _Safety-critical scoring fix: strict per-person distance cutoff prevents recommending distant shelters when closer alternatives exist._

### [v0.6.2](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.2) — 2026-04-14

- **Refresh par personne** — les abris sont désormais recherchés autour de la position actuelle de **chaque** personne, pas uniquement autour de `zone.home`. Avec 2 personnes éloignées, 2 zones sont couvertes. Fallback à `zone.home` si aucune personne n'a de position.
- _Per-person shelter search — each person's live location is queried independently with adaptive radius, results merged + deduplicated._

### [v0.6.1](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.1) — 2026-04-14

- Polish post-v0.6 : annonce TTS non-bloquante, sélection de la personne la plus proche pour l'annonce vocale, mapping neige/canicule Meteo France, DRY interne (helpers partagés), support multi-entry propre.

### [v0.6.0](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.6.0) — 2026-04-14

- **Routage OSRM réel** avec fallback haversine automatique, cache LRU 5 min et pré-filtre top-N (#9)
- **Mode exercice** — service `shelter_finder.trigger_alert` accepte `drill: true`, bannière jaune "EXERCICE", préfixe `[EXERCICE]` sur les push, préfixe vocal "Ceci est un exercice." (#10)
- **Annonces vocales TTS** — lecture automatique en français sur les media_player (auto-détection du service TTS, sauvegarde/restauration du volume) (#11)
- **Providers FR-Alert** _(non fonctionnels jusqu'à la v0.6.6, Géorisques retiré depuis)_ — polling automatique de Georisques (inondations, séismes, risques industriels) et Meteo France Vigilance (tempêtes, inondations). Déclenche un alert Shelter Finder si la zone de menace recoupe le rayon configuré (#13)
- **OptionsFlow 4 étapes** — Sources · Routage · Notifications · Avancé (#8)

### [v0.5.0](https://github.com/mathieumuzelet-hue/SecurityFamily/releases/tag/v0.5.0) et antérieurs

MVP : détection d'abris via Overpass, scoring par menace, notifications push avec lien navigation, rayon adaptatif, webhook, POI personnalisés, carte Lovelace Leaflet.

→ **Le [CHANGELOG complet](CHANGELOG.md) détaille chaque version.**

---

## Installation

### HACS (recommandé)

1. HACS → **Intégrations** → **+** → rechercher "Shelter Finder"
2. Installer, redémarrer Home Assistant
3. **Paramètres → Appareils & services → Ajouter une intégration → "Shelter Finder"**

### Manuelle

```bash
# Copier le dossier dans votre HA
cp -r custom_components/shelter_finder/ /config/custom_components/
```

Redémarrer HA, puis ajouter l'intégration via Paramètres.

---

## Configuration

### Install initial (2 étapes)

1. **Personnes & Rayon** — sélectionner les entités `person.*` à suivre, fixer la distance de recherche (km)
2. **Menaces** — cocher les types de menaces à activer, choisir le mode de transport par défaut

### Options

**Paramètres → Appareils & services → Shelter Finder → Configurer** ouvre un menu. Sa première ligne donne l'état des alertes automatiques. Chaque page s'enregistre séparément, sans toucher aux autres.

| Page | Contenu |
|---|---|
| **Alertes automatiques** | Alertes Météo-France, clé, vigilance orange ou rouge, fin automatique de l'alerte |
| **Téléphones et enceintes** | Temps entre deux relances et nombre maximum (0 = aucune), annonces vocales, enceintes, volume |
| **Recherche d'abris** | Distance (en km), recherche élargie, trajet réel, à pied ou en voiture |
| **Réglages avancés** | Département, fréquence de vérification (30 à 300 s), conservation de la liste des abris, moteur vocal, serveur d'itinéraires, serveur Overpass, étiquettes OpenStreetMap. Les valeurs par défaut conviennent à presque tous les foyers. |

Les changements d'options s'appliquent aussitôt, sans redémarrage. Seule exception : la distance de recherche et les étiquettes OpenStreetMap comptent à partir de la prochaine mise à jour de la liste des abris (toutes les 24 heures par défaut, ou tout de suite avec le service `shelter_finder.refresh_shelters`).

---

## Alertes automatiques Météo-France

_English version [below](#automatic-alerts-météo-france)._

### Obtenir la clé (gratuite)

1. Créer un compte sur [portail-api.meteofrance.fr](https://portail-api.meteofrance.fr/)
2. S'abonner à l'API de vigilance (**DPVigilance**)
3. Générer un jeton de type **API Key** et le copier en entier (environ 1 500 caractères)
4. Dans Home Assistant : **Shelter Finder → Configurer → Alertes automatiques**, activer les alertes Météo-France, coller la clé et valider

La clé est vérifiée auprès de Météo-France à l'enregistrement. Si elle est refusée, rien n'est enregistré. Si Météo-France ne répond pas, la clé est enregistrée avec un avertissement et les essais continuent.

La clé a une durée de vie limitée (un an par exemple). Un message apparaît dans **Paramètres → Réparations** 30 jours avant son expiration.

### Ce qui déclenche une alerte

- Couverture : métropole et Corse. L'outre-mer n'est pas pris en charge.
- Vent, orages, neige-verglas et canicule → menace `storm`. Pluie-inondation et crues → menace `flood`. Grand froid, avalanches et vagues-submersion ne sont pas pris en charge.
- Niveau : vigilance orange ou rouge (par défaut), ou rouge seulement. Les installations réglées avant la v0.6.8 sur la vigilance jaune (`minor`) gardent ce réglage tant qu'il n'est pas changé.
- Seule la vigilance en vigueur **maintenant** compte, jamais celle annoncée pour plus tard.
- La carte est téléchargée au plus une fois toutes les 5 minutes.

### Département et vie privée

Le département est trouvé d'après la position de `zone.home`, **envoyée à [geo.api.gouv.fr](https://geo.api.gouv.fr)** (service public français), une fois par démarrage puis à chaque changement de position. Pour ne rien envoyer, remplir **Département surveillé** (`75`, `2A`...) dans **Réglages avancés**.

### Savoir si ça marche

`binary_sensor.alert_source_problem` est `off` quand la source répond, `on` quand elle est en panne, et `unknown` si aucune source n'est activée. Ses attributs donnent le département surveillé, la dernière réussite et la dernière erreur. Un message apparaît aussi dans **Réparations** après 3 échecs de suite, ou tout de suite si la clé est absente ou refusée. Pendant une panne, une alerte en cours est conservée.

## Automatic alerts (Météo-France)

**Get the free key:** create an account on [portail-api.meteofrance.fr](https://portail-api.meteofrance.fr/), subscribe to the vigilance API (**DPVigilance**), generate an **API Key** token and copy all of it (about 1,500 characters). In Home Assistant, open **Shelter Finder → Configure → Automatic alerts**, turn on the Météo-France alerts and paste the key. It is checked when you save: a refused key is not saved; if Météo-France does not answer, the key is saved with a warning. Keys expire (after one year for example): a message shows up in **Settings → Repairs** 30 days before.

**What raises an alert:** mainland France and Corsica only. Wind, thunderstorms, snow/ice and heat waves raise a `storm`; rain and river floods raise a `flood`. Extreme cold, avalanches and coastal flooding are not supported. The alert is raised from an orange warning (default), or for red only. Only warnings in force **now** count, never those announced for later. The map is downloaded at most every 5 minutes.

**Department and privacy:** the department is found from the position of `zone.home`, which is **sent to [geo.api.gouv.fr](https://geo.api.gouv.fr)** (French public service) once per start and whenever it changes. Fill in **Department to watch** (`75`, `2A`...) in **Advanced settings** to send nothing.

**Is it working?** `binary_sensor.alert_source_problem` is `off` when the source answers, `on` when it fails and `unknown` when no source is enabled. Its attributes give the department, the last success and the last error. A message also shows up in **Repairs** after 3 failures in a row, or at once if the key is missing or refused. An active alert is kept during an outage.

**Géorisques was removed:** it lists the permanent risks of a town, not alerts. Installs that had it enabled keep working, the option is ignored.

---

## Notifications d'alerte

_English version [below](#alert-notifications)._

Toute alerte (service, bouton, webhook ou Météo-France) est envoyée à **toutes les personnes suivies**. Sans position ou sans abri connu, la notification le dit et renvoie aux consignes des autorités.

- **« Je suis à l'abri »** : ce bouton de la notification confirme la personne (attribut `persons_safe` de `binary_sensor.alert`) et arrête ses relances. Seule la notification de l'alerte en cours est valable.
- **Relances** : les autres sont relancés toutes les 5 minutes, 3 fois au plus après le premier envoi (réglable, 0 = aucune relance), avec l'abri recalculé selon leur position du moment.
- **Exercices** : un exercice est refusé pendant une vraie alerte. Une vraie alerte, Météo-France comprise, remplace un exercice en cours.
- **Voix** : sur les enceintes, avec un service `tts.*_say` s'il existe, sinon avec un moteur `tts.xxx` (`tts.speak`), de préférence en français. Le moteur peut être choisi dans les options.
- **Fin d'alerte** : l'annulation arrête les relances et envoie une notification de fin.

### Relier chaque téléphone à sa personne

Dans **Paramètres → Personnes**, ajoutez à chaque personne le traceur de son application Home Assistant. Tous ses téléphones reliés sont prévenus. À défaut, le téléphone est cherché par son nom : `mobile_app_alice` pour `person.alice`, sinon le seul téléphone dont le nom contient le mot `alice`. Si aucun n'est trouvé, une notification apparaît dans Home Assistant au moment de l'alerte.

### Autoriser le son en mode silencieux

Les vraies alertes demandent à sonner même en mode silencieux ou « Ne pas déranger ». **Le téléphone doit l'autoriser** :

- **iPhone** : autoriser les **alertes critiques** pour Home Assistant dans les réglages de notifications.
- **Android** : la notification utilise le canal d'alarme (`alarm_stream`). Le volume des **alarmes** ne doit pas être à zéro, et « Ne pas déranger » doit laisser passer les alarmes.

Les exercices et les fins d'alerte n'utilisent jamais ce passage outre : un exercice réussi ne prouve donc pas que le téléphone sonnera en mode silencieux. Sur iPhone, une alerte critique ne peut pas être remplacée : les relances et la fin d'alerte s'ajoutent aux notifications précédentes.

L'alerte en cours n'est pas conservée si Home Assistant redémarre ou si les options sont modifiées.

## Alert notifications

Every alert (service, button, webhook or Météo-France) is sent to **everyone tracked**. Without a position or a known shelter, the notification says so and refers to the instructions of the authorities.

- **"Je suis à l'abri" (I'm safe):** this button confirms the person (`persons_safe` attribute of `binary_sensor.alert`) and stops their reminders. Only the notification of the current alert counts.
- **Reminders:** the others are reminded every 5 minutes, at most 3 times after the first notification (configurable, 0 = none), with the shelter recomputed from their current position.
- **Drills:** a drill is refused during a real alert. A real alert, including Météo-France, replaces a running drill.
- **Voice:** on the speakers, with a `tts.*_say` service if there is one, otherwise with a `tts.xxx` engine (`tts.speak`), preferably in French. The engine can be chosen in the options.
- **End of alert:** cancelling stops the reminders and sends an end notification.

**Link each phone to its person:** in **Settings → People**, add the tracker of the Home Assistant app to each person. All linked phones are notified. Otherwise the phone is searched by name: `mobile_app_alice` for `person.alice`, or the only phone whose name contains the word `alice`. If none is found, a notification shows up in Home Assistant during the alert.

**Sound in silent mode:** real alerts ask to ring even in silent or Do Not Disturb mode. **The phone must allow it.** On iPhone, allow **critical alerts** for Home Assistant in the notification settings. On Android, the alarm channel is used (`alarm_stream`): the **alarm** volume must not be zero and Do Not Disturb must let alarms through. Drills and end notices never bypass silent mode, so a successful drill does not prove that the phone will ring in silent mode. On iPhone, critical alerts cannot be replaced: reminders and the end notice add up.

The current alert is lost if Home Assistant restarts or the options are changed.

---

## Comment identifier les capteurs utiles

Après installation, Shelter Finder crée automatiquement plusieurs entités. Voici comment les repérer dans Home Assistant.

### Dans **Paramètres → Appareils & services → Shelter Finder**

L'intégration regroupe toutes ses entités. Ouvre la carte de l'intégration pour voir la liste complète.

### Entités principales

| Entité | Description | Exemple d'usage |
|---|---|---|
| `sensor.{person}_shelter_nearest` | Nom du meilleur abri pour cette personne | Afficher dans un card Markdown |
| `sensor.{person}_shelter_distance` | Distance (m) vers l'abri recommandé | Automation : "si distance > 5000m, notifier" |
| `sensor.{person}_shelter_eta` | Temps de trajet estimé (min) | Affichage sur dashboard |
| `binary_sensor.alert` | `on` si une alerte est active | Trigger pour automations d'urgence |
| `binary_sensor.alert_source_problem` | `on` si les alertes automatiques ne peuvent pas être reçues (v0.6.6) | Être prévenu d'une panne |
| `sensor.alert_type` | Type de menace courante (storm, flood...) | Adapter les notifications au type |
| `button.trigger_alert` | Déclencher une alerte (tempête par défaut) | Bouton dashboard |
| `button.cancel_alert` | Annuler l'alerte active | Bouton dashboard |
| `button.drill_alert_exercice` (tempête), `button.drill_alert_earthquake_exercice`, `button.drill_alert_attack_exercice`, `button.drill_alert_armed_conflict_exercice`, `button.drill_alert_flood_exercice`, `button.drill_alert_nuclear_chemical_exercice` | Déclencher un **exercice** par type de menace (v0.6.5) | Tester la réception sur chaque téléphone |

### Attributs utiles

Le sensor `sensor.{person}_shelter_nearest` expose en attributs :
- `latitude`, `longitude` — coordonnées de l'abri (pour lien navigation)
- `shelter_type` — `subway`, `bunker`, `civic`, `school`...
- `distance_m` — distance réelle (OSRM si activé), sinon à vol d'oiseau. Les deux ne sont jamais comparées entre elles : si le serveur ne répond pas, tout est calculé à vol d'oiseau
- `eta_minutes` — temps de marche estimé
- `route_source` — `"osrm"` ou `"haversine"` (v0.6)

Le `binary_sensor.alert` expose :
- `threat_type` — type de menace
- `triggered_at` — timestamp de déclenchement
- `triggered_by` — `"service"`, `"button"`, `"webhook:<source>"` ou `"provider:meteo_france"`
- `drill` — `true` si mode exercice (v0.6)
- `persons_total` — liste des personnes suivies (v0.6.7)
- `persons_safe` — liste des personnes ayant confirmé être en sécurité
- `shelter_count` — nombre d'abris connus, vide tant qu'aucune liste n'a pu être téléchargée (v0.6.8)
- `shelter_list` — état de la liste des abris (v0.6.8) : `searching` (premier téléchargement en cours), `missing` (échec, aucune liste), `outdated` (ancienne liste, en attente de mise à jour), `up_to_date`

### Quand la liste des abris n'arrive pas

La liste vient de serveurs Overpass publics, parfois lents ou en panne. Shelter Finder démarre sans les attendre : boutons, notifications et vigilance Météo-France fonctionnent, et une alerte prévient tout le monde même sans abri à proposer. La dernière liste téléchargée, même ancienne, sert en attendant. S'il n'y en a aucune, les capteurs d'abri sont `unavailable` et la carte l'indique.

Après un échec, un nouvel essai a lieu au bout de 5, 15, 30 puis 60 minutes, puis toutes les heures. Au démarrage de Home Assistant, la recherche et les alertes automatiques commencent une fois le démarrage terminé, quand la position des personnes et les téléphones sont connus.

### Truc rapide pour tout lister

Dans **Outils de développement → États** : filtre par `shelter_finder` ou par nom de personne pour voir tous les capteurs disponibles en un coup d'œil.

---

## Carte Lovelace

```yaml
type: custom:shelter-map-card
title: Shelter Finder
entities:
  - person.alice
  - person.bob
default_zoom: 13
height: 400px
show_radius: true
```

Affiche : marqueurs personnes (cercles colorés), marqueurs abris (icônes par type), **abri recommandé** avec étoile et halo pulsant, lignes de route pointillées, popups cliquables, **bannière d'alerte rouge** (ou jaune "EXERCICE" en mode drill v0.6).

La ressource JS est enregistrée automatiquement — pas de YAML à éditer.

### Vue de départ

La carte s'ouvre sur la personne connectée à Home Assistant si elle fait partie de la carte, sinon sur le domicile (ou, si personne n'est à proximité, sur la première personne localisée), avec toutes les personnes à moins de 10 km. Au-dessus de la carte, un bouton par personne et un bouton **Tout le monde** mènent aux autres.

### Fond de carte

La carte utilise la première source disponible :

1. **`tile_url`**, si cette option est remplie ;
2. **Home Assistant 2026.10 ou plus récent** : son fond de carte intégré (OpenStreetMap), dans le monde entier. Les images passent par votre serveur Home Assistant ;
3. **sinon, le Plan IGN**, gratuit et sans clé, mais **limité à la France**. Ailleurs, un message l'indique au-dessus de la carte. Le navigateur demande les images directement à l'IGN, qui voit donc son adresse IP et la zone affichée.

Pour choisir un autre fournisseur :

```yaml
type: custom:shelter-map-card
entities:
  - person.alice
tile_url: https://tuiles.example.org/{z}/{x}/{y}.png
tile_attribution: © Nom du fournisseur
```

`tile_url` doit contenir `{z}`, `{x}` et `{y}`. `tile_attribution` est la mention demandée par le fournisseur (texte simple). N'indiquez pas `tile.openstreetmap.org` : ce serveur refuse les demandes venant de Home Assistant.

---

## Services

| Service | Description |
|---|---|
| `shelter_finder.trigger_alert` | Déclencher une alerte (param `threat_type`, optionnel `drill: true`, `message`) |
| `shelter_finder.cancel_alert` | Annuler l'alerte active |
| `shelter_finder.refresh_shelters` | Forcer un refresh du cache des abris |
| `shelter_finder.add_custom_poi` | Ajouter un abri personnalisé (cave, voisin...) |
| `shelter_finder.confirm_safe` | Confirmer qu'une personne est en sécurité |

---

## Webhook externe

```bash
curl -X POST https://ton-ha/api/webhook/sf_xxxx \
  -H "Content-Type: application/json" \
  -d '{"threat_type": "storm", "source": "fr-alert"}'
```

Le champ facultatif `message` est ajouté au début des notifications (v0.6.7).

L'ID webhook s'affiche dans les Options de l'intégration.

---

## Types de menaces et scoring

Le choix du meilleur abri combine **type de menace × type d'abri × distance**. La matrice ci-dessous donne le score de base (0 = inutile/dangereux, 10 = idéal). Le score final ajoute un bonus de proximité.

| Type abri | 🌪️ Tempête | 🌍 Séisme | 🎯 Attaque | ⚔️ Conflit armé | 🌊 Inondation | ☢️ Nucléaire/Chimique |
|---|---|---|---|---|---|---|
| **subway** (métro) | **10** | 2 | 9 | **10** | 1 | 8 |
| **bunker** | 9 | 2 | **10** | **10** | 1 | **10** |
| **civic** (mairie) | 8 | 3 | 7 | 6 | **8** | 4 |
| **school** (école) | 7 | 4 | 5 | 5 | 7 | 3 |
| **worship** (lieu de culte) | 6 | 3 | 6 | 4 | 6 | 2 |
| **shelter** (abri générique OSM) | 5 | 5 | 3 | 3 | 4 | 1 |
| **sports** (gymnase) | 4 | 7 | 2 | 2 | 5 | 1 |
| **hospital** | 3 | 4 | 4 | 4 | 7 | 3 |
| **government** (bât. officiel) | 3 | 3 | 6 | 5 | 7 | 4 |
| **police** (commissariat) _v0.6.4_ | 5 | 3 | **9** | 6 | 5 | 3 |
| **open_space** (terrain ouvert) | 1 | **10** | 1 | 1 | 3 | 0 |

**Logique** : tempête → souterrains/enfermés · séisme → **inversé** (fuir les structures, préférer l'ouvert) · attaque/conflit → bunker/métro/police · inondation → bâtiments en hauteur · NRBC → étanchéité (bunker).

**Formule finale (v0.6.3+)** :
```
1. Filtrer par personne : shelters à ≤ search_radius × 1.5 (élargi à × 3 si < 3 candidats)
2. score = table[menace][type] × 10 + max(0, 10 × (1 - distance_m / 15000))
3. Le plus haut score gagne
```

**Surcharger** : créer `shelter_finder_scores.yaml` dans `/config` avec ta propre matrice.

---

## Modèles d'automatisation

### 1. Déclencher un exercice mensuel automatiquement (v0.6)

```yaml
automation:
  - alias: "Exercice Shelter Finder — 1er du mois à 11h"
    trigger:
      - platform: time
        at: "11:00:00"
    condition:
      - condition: template
        value_template: "{{ now().day == 1 }}"
    action:
      - service: shelter_finder.trigger_alert
        data:
          threat_type: storm
          drill: true
          message: "Exercice mensuel — pas de panique"
```

### 2. Recevoir une notification avec lien navigation en cas d'alerte

> Depuis la v0.6.7, l'intégration envoie elle-même ces notifications. Cette automatisation ne sert plus que pour un message différent ; sinon, supprimez-la pour éviter les doublons.

```yaml
automation:
  - alias: "Notification abri sur alerte"
    trigger:
      - platform: state
        entity_id: binary_sensor.alert
        to: "on"
    action:
      - service: notify.mobile_app_pixel_alice
        data:
          title: >
            {% if state_attr('binary_sensor.alert', 'drill') %}[EXERCICE] {% endif %}
            ALERTE {{ states('sensor.alert_type') | upper }}
          message: >
            Abri : {{ states('sensor.alice_shelter_nearest') }}
            ({{ states('sensor.alice_shelter_distance') }}m,
            ~{{ states('sensor.alice_shelter_eta') }} min)
          data:
            url: >-
              https://www.google.com/maps/dir/?api=1&destination={{
              state_attr('sensor.alice_shelter_nearest', 'latitude') }},{{
              state_attr('sensor.alice_shelter_nearest', 'longitude') }}&travelmode=walking
            priority: high
```

### 3. Alerter si un proche est trop loin de tout abri

```yaml
automation:
  - alias: "Alerte eloignement abri"
    trigger:
      - platform: numeric_state
        entity_id: sensor.alice_shelter_distance
        above: 5000
        for: "00:10:00"
    action:
      - service: notify.mobile_app_pixel_alice
        data:
          title: "Shelter Finder"
          message: >
            Tu es a {{ states('sensor.alice_shelter_distance') }}m du premier abri.
```

### 4. Auto-annuler quand tout le monde est en sécurité

```yaml
automation:
  - alias: "Auto-cancel alerte quand tout le monde en securite"
    trigger:
      - platform: state
        entity_id: binary_sensor.alert
        attribute: persons_safe
    condition:
      - condition: template
        value_template: >
          {{ state_attr('binary_sensor.alert', 'persons_safe') | length ==
             state_attr('binary_sensor.alert', 'persons_total') | length }}
    action:
      - service: shelter_finder.cancel_alert
```

### 5. Forcer un refresh quotidien des abris (v0.6.2+ : par personne)

```yaml
automation:
  - alias: "Refresh abris quotidien"
    trigger:
      - platform: time
        at: "03:30:00"
    action:
      - service: shelter_finder.refresh_shelters
```

### 6. Dashboard conditionnel

```yaml
type: conditional
conditions:
  - entity: binary_sensor.alert
    state: "on"
card:
  type: markdown
  content: >
    ## {% if state_attr('binary_sensor.alert', 'drill') %}[EXERCICE] {% endif %}ALERTE
    {{ states('sensor.alert_type') | upper }}

    | Personne | Abri | Distance | ETA |
    |---|---|---|---|
    | Alice | {{ states('sensor.alice_shelter_nearest') }} | {{ states('sensor.alice_shelter_distance') }}m | {{ states('sensor.alice_shelter_eta') }} min |
    | Bob | {{ states('sensor.bob_shelter_nearest') }} | {{ states('sensor.bob_shelter_distance') }}m | {{ states('sensor.bob_shelter_eta') }} min |
```

### 7. Intégration webhook FR-Alert (système externe)

```bash
# Depuis n'importe quel outil (curl, Node-RED, n8n...)
curl -X POST https://ton-ha/api/webhook/sf_xxxx \
  -H "Content-Type: application/json" \
  -d '{"threat_type": "attack", "source": "fr-alert"}'
```

### 8. Annonce TTS personnalisée sur enceinte (v0.6)

Par défaut, Shelter Finder annonce automatiquement l'alerte sur les media_player configurés (Options → Téléphones et enceintes). Pour une annonce additionnelle :

```yaml
automation:
  - alias: "Annonce custom sur Echo salon"
    trigger:
      - platform: state
        entity_id: binary_sensor.alert
        to: "on"
    action:
      - service: tts.google_translate_say
        data:
          entity_id: media_player.echo_salon
          message: >
            Attention, une alerte {{ states('sensor.alert_type') }} est active.
            Rejoins {{ states('sensor.alice_shelter_nearest') }} au plus vite.
```

---

## Contribuer

Issues et PRs bienvenus — voir les [issues ouvertes](https://github.com/mathieumuzelet-hue/SecurityFamily/issues).

Pour le dev local : `pip install -r requirements_test.txt && pytest` (nécessite `homeassistant` + deps).

## Licence

MIT
