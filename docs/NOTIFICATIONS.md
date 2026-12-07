# Notifications

## Kanály
MVP:
- in-app,
- Web Push jako opt-in provider abstraction,
- E-mail jako opt-in provider abstraction (bez povinného SaaS, issue #346).

E-mail není hard dependency. `EmailProvider` je volitelný Protocol; pokud není
nastaven, e-mailová notifikace se označí jako `FAILED` (`EMAIL_NOT_AVAILABLE`).

### E-mail
- Poskytovatel (`EmailProvider`) je abstrakce; výchozím lokálním základem je
  `LocalEmailSink` (in-process, žádné síťové volání, žádný externí servis).
- `email_opt_in: bool` povrch `NotificationRequest` řídí, zda se vytvoří
  e-mailový řádek v outboxu (paralela k `web_push_opt_in`).
- E-mailová adresa se nikdy neukládá do tabulky `notifications`; předává se
  jako `email_recipient` při `dispatch` a objednává se přímo k poskytovateli.
- `UnsubscribeStrategy` generuje `List-Unsubscribe` a `List-Unsubscribe-Post`
  hlavičky. Token je deterministický hash `user_id` (nikoliv notification ID),
  aby nemohl být použit k korelaci konkrétních notifikací.
- `BounceHandler` + `InMemoryBounceRegistry` zaznamenává napadené adresy a
  potlačují opakované pokusy (`EMAIL_BOUNCED`).
- `EmailTemplate` renderuje subject, text i responsivní HTML (viewport meta,
  `lang='cs'`, escapování obsahu).

## Privacy
Push payload nekopíruje celý natural-language projektový záměr. Nese pouze stručnou zprávu a notification ID.

Web Push endpoint/keys se v persistence modelu ukládají jako ciphertext fields; konkrétní encryption/key-management implementation patří do security/deployment vrstvy.

E-mailové adresy se v notification store nikdy neukládají. Poskytovatelé a bounce registry jsou odpovědné za šifrování/ukládání adres; konkrétní key-management patří do security/deployment vrstvy. Obsah e-mailu se nevpisuje do aplikačních logů.

## Deduplikace
Každý logical notification request má `dedupe_base`. Channel přidá vlastní suffix.

Stejný outbox event proto nevytvoří dvakrát stejnou in-app/push/e-mail notifikaci.

## Project Watch
Pozitivní notifikace:
- MATCHED,
- NEEDS_INFORMATION.

Verified INELIGIBLE, finance-not-applicable a weak relevance nevytvářejí „nová možnost“ notifikaci.

## Change events
- CRITICAL / IMPORTANT → in-app + push (pokud opt-in),
- INFORMATIONAL → in-app,
- EDITORIAL → bez notifikace.

## Deadline reminders
Default thresholdy:
60 / 30 / 14 / 7 / 3 / 1 den.

Planner generuje threshold pouze v odpovídající kalendářní den a dedupe key zajišťuje jednorázové doručení.

## Fallback
Selhání Web Push i E-mail nesmí odstranit ani blokovat in-app notification.
Neúspěch jednoho kanálu (např. chybějící poskytovatel) označí pouze daný kanál
jako `FAILED` a neovlivní ostatní kanály.
