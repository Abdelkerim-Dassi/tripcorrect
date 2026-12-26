"""The words on an agency's public page, in each language it can be shown in."""

from __future__ import annotations

AGENCY_PAGE = {
    "en": {
        "title": "Check your trip plan",
        "headline": "Did an AI plan your trip? Let's check it.",
        "intro": "Paste your itinerary. Each place is looked up on the map, and closed days, wrong cities "
                 "and days that don't fit are flagged. Free, in about a minute.",
        "paste": "Your itinerary",
        "paste_hint": "from ChatGPT, Gemini, a blog or your own notes",
        "placeholder": "Day 1 – Tunis: Medina, Zitouna Mosque, lunch at Dar El Jeld, Bardo Museum…",
        "start": "First day of the trip",
        "start_hint": "needed to catch closed days",
        "halal": "Also flag Friday prayer and Ramadan",
        "check": "Check my trip",
        "privacy": "Your text is used for the check and not kept, unless you choose to send it to {name} below.",
        "reading": "Reading the itinerary…",
        "looking_up": "Looking up place {n} of {total}: {place}",
        "hours": "Checking opening days…",
        "wait": "Places are looked up one per second, so a long trip takes about a minute.",
        "full": "Online checks are paused for today. Send us your plan and we'll look at it ourselves.",
        "ask_title": "Let {name} fix this trip",
        "ask_problems": "We'll sort out what the check found and send you a plan that works.",
        "ask_clean": "Want help booking it, or a second opinion? Send it to us.",
        "ask_plain": "Send us your plan",
        "your_name": "Your name",
        "contact": "WhatsApp number or email",
        "travellers": "How many travellers?",
        "message": "Anything we should know?",
        "message_hint": "budget, dates, what matters to you",
        "consent": "Send my plan and these details to {name} so they can answer me. They are deleted after 180 days.",
        "send": "Send my trip",
        "sending": "Sending…",
        "sent": "Sent. {name} will reply to {contact}.",
        "whatsapp_now": "Continue on WhatsApp",
        "email_now": "Write an email",
        "whatsapp_text": "Hello, I checked my trip to {destination} on your page. Can you help me with it?",
        "again": "Check another plan",
        "copy_link": "Copy report link",
        "copied": "✓ Link copied",
        "checked_with": "Checked with",
        "privacy_link": "Privacy",
        "website": "Website",
        "report_title": "Trip check",
        "checked_on": "Checked on {date}",
        "starts": "trip starts {date}",
        "print": "Print / PDF",
        "network": "The connection dropped. Please try again.",
    },
    "fr": {
        "title": "Vérifiez votre programme de voyage",
        "headline": "Une IA a planifié votre voyage ? Vérifions-le.",
        "intro": "Collez votre programme. Chaque lieu est recherché sur la carte, et nous signalons les jours de "
                 "fermeture, les erreurs de ville et les journées trop chargées. Gratuit, en une minute environ.",
        "paste": "Votre programme",
        "paste_hint": "de ChatGPT, de Gemini, d'un blog ou vos propres notes",
        "placeholder": "Jour 1 – Tunis : médina, mosquée Zitouna, déjeuner au Dar El Jeld, musée du Bardo…",
        "start": "Premier jour du voyage",
        "start_hint": "nécessaire pour repérer les jours de fermeture",
        "halal": "Signaler aussi la prière du vendredi et le ramadan",
        "check": "Vérifier mon voyage",
        "privacy": "Votre texte sert à la vérification et n'est pas conservé, sauf si vous choisissez de l'envoyer "
                   "à {name} ci-dessous.",
        "reading": "Lecture du programme…",
        "looking_up": "Recherche du lieu {n} sur {total} : {place}",
        "hours": "Vérification des jours d'ouverture…",
        "wait": "Les lieux sont recherchés un par seconde : un long voyage prend environ une minute.",
        "full": "Les vérifications en ligne sont en pause aujourd'hui. Envoyez-nous votre programme, nous "
                "l'étudierons nous-mêmes.",
        "ask_title": "Confiez ce voyage à {name}",
        "ask_problems": "Nous corrigeons ce que la vérification a relevé et vous envoyons un programme qui tient.",
        "ask_clean": "Besoin d'aide pour réserver, ou d'un deuxième avis ? Envoyez-le-nous.",
        "ask_plain": "Envoyez-nous votre programme",
        "your_name": "Votre nom",
        "contact": "Numéro WhatsApp ou e-mail",
        "travellers": "Combien de voyageurs ?",
        "message": "Quelque chose à préciser ?",
        "message_hint": "budget, dates, ce qui compte pour vous",
        "consent": "Envoyer mon programme et ces informations à {name} pour recevoir une réponse. Ils sont supprimés "
                   "après 180 jours.",
        "send": "Envoyer mon voyage",
        "sending": "Envoi…",
        "sent": "C'est envoyé. {name} vous répondra à {contact}.",
        "whatsapp_now": "Continuer sur WhatsApp",
        "email_now": "Écrire un e-mail",
        "whatsapp_text": "Bonjour, j'ai vérifié mon voyage à {destination} sur votre page. Pouvez-vous m'aider ?",
        "again": "Vérifier un autre programme",
        "copy_link": "Copier le lien du rapport",
        "copied": "✓ Lien copié",
        "checked_with": "Vérifié avec",
        "privacy_link": "Confidentialité",
        "website": "Site web",
        "report_title": "Vérification du voyage",
        "checked_on": "Vérifié le {date}",
        "starts": "départ le {date}",
        "print": "Imprimer / PDF",
        "network": "La connexion a été interrompue. Réessayez.",
    },
}

#: /agencies and /agences: the page that sells the plan to an agency.
PITCH = {
    "en": {
        "path": "/agencies", "other": "/agences", "other_name": "Français",
        "title": "Turn your clients' AI trip plans into bookings · TripCorrect",
        "description": "A page with your agency's name where clients check the trip an AI planned for them, see what "
                       "doesn't hold, and send it to you to fix.",
        "badge": "For travel agencies and advisors",
        "headline": "Your clients arrive with an AI plan. Turn it into a booking.",
        "sub": "Give them a page with your name on it. They paste the plan, see what doesn't hold, and send it to you "
               "to fix.",
        "proof": "In a survey of 1,600 North American travel advisors, 89% had clients arrive with their own AI "
                 "research.",
        "proof_source": "Goway survey, reported by Travelweek, November 2026",
        "steps": [
            ("Share your page", "On your website, in your Instagram bio, or in reply to “ChatGPT made me this”."),
            ("The client checks the plan", "Closed days, places in the wrong city, places that don't exist, days with "
                                           "too much road. In your colours, with your logo."),
            ("You get the request", "Their plan, the report, their dates and how to reach them, on your dashboard. "
                                    "They can carry on with you on WhatsApp straight away."),
        ],
        "also_title": "And for the trips you write yourself",
        "also": ["Check an itinerary before it goes to the client, and send a dated report with your logo.",
                 "Dates moved? Check the same trip again in seconds.",
                 "See which trips leave soon, and check them once more before departure.",
                 "Friday prayer, Ramadan and Eid are taken into account. Reports in English or French."],
        "example": "See an example report",
        "price_title": "Price",
        "price_live": "{trial} checks free, then {price} a month for {monthly} checks. No commission on your sales.",
        "price_pilot": "{trial} checks free. We're trying this out with a first group of agencies; the planned price is "
                       "{price} a month for {monthly} checks, with no commission on your sales.",
        "limits": "The check is a second pair of eyes, not a guarantee. It says exactly what it could and couldn't check.",
        "form_title": "Open your page",
        "form_hint": "It takes a minute. No card.",
        "name": "Agency name", "email": "Email", "email_hint": "shown to your clients",
        "whatsapp": "WhatsApp number", "whatsapp_hint": "with country code; clients can write to you there",
        "website": "Website", "optional": "optional", "language": "Language of your page and reports",
        "accept": 'I accept the <a href="/terms" target="_blank">terms</a> and have read the '
                  '<a href="/privacy" target="_blank">privacy page</a>.',
        "go": "Open my page", "closed": "Agency pages aren't open yet. Please come back soon.",
        "network": "The connection dropped. Please try again.",
    },
    "fr": {
        "path": "/agences", "other": "/agencies", "other_name": "English",
        "title": "Transformez les voyages planifiés par IA en réservations · TripCorrect",
        "description": "Une page au nom de votre agence où vos clients vérifient le voyage planifié par une IA, voient "
                       "ce qui ne tient pas et vous l'envoient à corriger.",
        "badge": "Pour les agences et conseillers de voyage",
        "headline": "Vos clients arrivent avec un programme fait par une IA. Faites-en une réservation.",
        "sub": "Donnez-leur une page à votre nom. Ils collent leur programme, voient ce qui ne tient pas et vous "
               "l'envoient à corriger.",
        "proof": "Sur 1 600 conseillers de voyage interrogés en Amérique du Nord, 89 % ont déjà reçu des clients "
                 "venus avec leurs propres recherches faites par IA.",
        "proof_source": "enquête Goway, citée par Travelweek, novembre 2026",
        "steps": [
            ("Partagez votre page", "Sur votre site, dans votre bio Instagram, ou en réponse à « ChatGPT m'a fait ça »."),
            ("Le client vérifie son programme", "Jours de fermeture, lieux dans la mauvaise ville, lieux qui n'existent "
                                                "pas, journées avec trop de route. À vos couleurs, avec votre logo."),
            ("Vous recevez la demande", "Son programme, le rapport, ses dates et ses coordonnées, dans votre tableau de "
                                        "bord. Il peut continuer tout de suite avec vous sur WhatsApp."),
        ],
        "also_title": "Et pour les voyages que vous rédigez vous-même",
        "also": ["Vérifiez un programme avant de l'envoyer au client, avec un rapport daté à votre logo.",
                 "Les dates changent ? Vérifiez le même voyage à nouveau en quelques secondes.",
                 "Voyez quels voyages partent bientôt et vérifiez-les une dernière fois avant le départ.",
                 "Prière du vendredi, ramadan et Aïd pris en compte. Rapports en français ou en anglais."],
        "example": "Voir un exemple de rapport",
        "price_title": "Tarif",
        "price_live": "{trial} vérifications gratuites, puis {price} par mois pour {monthly} vérifications. Aucune "
                      "commission sur vos ventes.",
        "price_pilot": "{trial} vérifications gratuites. Nous testons cette offre avec un premier groupe d'agences ; le "
                       "tarif prévu est de {price} par mois pour {monthly} vérifications, sans commission sur vos ventes.",
        "limits": "La vérification est un deuxième regard, pas une garantie. Elle dit exactement ce qu'elle a pu vérifier "
                  "ou non.",
        "form_title": "Ouvrez votre page",
        "form_hint": "Une minute suffit. Sans carte bancaire.",
        "name": "Nom de l'agence", "email": "E-mail", "email_hint": "visible par vos clients",
        "whatsapp": "Numéro WhatsApp", "whatsapp_hint": "avec l'indicatif du pays ; vos clients pourront vous y écrire",
        "website": "Site web", "optional": "facultatif", "language": "Langue de votre page et des rapports",
        "accept": 'J\'accepte les <a href="/terms" target="_blank">conditions</a> et j\'ai lu la page '
                  '<a href="/privacy" target="_blank">confidentialité</a> (en anglais).',
        "go": "Ouvrir ma page", "closed": "Les pages d'agence ne sont pas encore ouvertes. Revenez bientôt.",
        "network": "La connexion a été interrompue. Réessayez.",
    },
}
