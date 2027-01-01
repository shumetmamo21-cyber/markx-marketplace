# The answers for Google's forms about data (D-204)

Written from what the code does, and the same as the draft of the privacy notice (`apps/api/markx/rules/drafts/privacy.en.md`). **Whoever changes what MarkX keeps changes both.** How sure the questions are: `rules.md`, at the top; the form may ask in other words.

## "Data safety", first page

| Question | Answer |
| --- | --- |
| Does your app collect or share any of the required user data types? | Yes |
| Is all of the user data encrypted in transit? | Yes |
| Which ways are there to make an account? | Username and password; other (Telegram) |
| The address where people can ask for their account to be deleted | the site's address and `/en/delete-account` |
| Can people ask for some data to be deleted without the account? | Yes: an order without an account; places, photos of the gate and the Telegram account one by one |

## What is collected

"Collected" is everything that leaves the phone and is kept. "Shared": **no** for each. A shop gets name, number and place of somebody who orders from it, because that person orders: Google does not call that sharing (10787469, "user-initiated"). Google Cloud, Google's mail service, Telegram and the makers of browsers carry things for MarkX. **If the lawyer sees this otherwise, "Name", "Address", "Phone number" and "Precise location" become "shared", for "App functionality".**

| Google's name for it | Collected | Must one give it? | For what | In MarkX |
| --- | --- | --- | --- | --- |
| Name | Yes | To order | App functionality, Account management | The account; who gets an order |
| Email address | Yes | No | App functionality, Account management, Developer communications | Signing in, news of an order |
| User IDs | Yes | Yes, with an account | App functionality, Account management | The number of the account; of a Telegram that one connects |
| Address | Yes | To order something that is brought | App functionality | The place of delivery |
| Phone number | Yes | To order | App functionality, Account management, Fraud prevention | The same |
| Other info (personal) | Yes | Only who opens a shop | App functionality, Fraud prevention | Tax number, licence number |
| User payment info | Yes | Only who opens a shop | App functionality | The number of the account into which a shop is paid. Of buyers: none |
| Purchase history | Yes | To order | App functionality, Fraud prevention | Orders and bills |
| Other financial info | No | | | |
| Precise location | Yes | No | App functionality | Only when the button for it is pressed: the point on the map for a delivery, or of a shop |
| Approximate location | Yes | No | App functionality | The town or area, as it is chosen |
| Photos | Yes | No; who opens a shop: yes | App functionality, Fraud prevention | The gate, goods that are wrong, a shop's products and papers |
| Files and docs | Yes | No | App functionality | What a shop sells as a file, on the site |
| Emails; SMS; other in-app messages | In-app messages: yes | No | App functionality | Questions to a shop, words about an order or a problem |
| In-app search history | Yes | No | App functionality, Analytics | What was searched for, 180 days |
| App interactions | No | | | MarkX counts no taps and no visits of pages |
| Other user-generated content | Yes | No | App functionality | Reviews, questions, reports |
| Crash logs; diagnostics | No | | | |
| Device or other IDs | Yes | No | App functionality, Fraud prevention | Where a phone is reached that said yes to news; that a browser signed in before |
| Contacts, calendar, web history, installed apps, health, video, audio | No | | | |

"Processed ephemerally": no, for each. "Is this data required, or can users choose?": as in the third column; where it says "to order", choose **Users can choose**, because one can look around without it.

## Content rating

Category: **Shopping** or "All other app types". Violence, sexuality, drugs, gambling, rude language: **no**; what shops may not sell is a page of its own (`/en/banned-items`), and staff take it down. "Can users interact or exchange content?" **Yes** (questions, reviews). "Does the app share the user's location with other users?" **Yes**: the shop that brings an order, and its rider, see the place. "Can users buy digital goods?" **No**, not in the app. "Cash rewards or gambling?" **No**.

## Money

"My app doesn't provide any financial features."
