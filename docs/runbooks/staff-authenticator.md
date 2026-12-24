# A staff member's password and authenticator (D-151)

**Tested** in pytest and in a browser journey. **Real world**: not used on a real server yet.

## Changing them, when both are at hand

Every member of staff does it alone: staff area, "More" (on a computer: beside the page), "My
sign-in". A new password needs the old one and a code. A new authenticator needs the password
and a code from the old one, and counts only once a code from the new one was typed.

## Somebody lost the authenticator

**There is another super administrator.** They open "Staff", press "Lost the authenticator?"
beside the name, read whom the link is for and confirm. The link works once, for 24 hours
(PROVISIONAL P-151-2). Give it to that person only. It opens nothing by itself: the person
signs in with their own Telegram account and types their staff password first.

**It is the only super administrator.** Whoever runs the server makes the link there:

```bash
cd /opt/markx
sudo infra/production/deploy.sh staff-authenticator
```

1. It names the only super administrator and the last four digits of the number. When that is
   not who asked you, stop.
2. Type `yes`, and then those four digits (or the email address, when the account has no
   number).
3. The link stands on the screen, and nowhere else: not in a log, not in a file. Pass it on in
   a call or in a chat with that person, and clear the screen (`clear`).
4. The person gets a message in Telegram that a link was made. When they did not ask for it,
   make another one at once and throw it away: a newer link ends the one before.

`staff-authenticator en` makes a link to the English page. It refuses when there is more than
one super administrator: then another one makes the link in the staff area.

**Before it: be sure that it is that person.** Call them on the number you know, not on one
that came with the request.

## What it does not do

- A forgotten **staff password** has no way back yet: neither the page nor the command changes
  it without the old one.
- **Two super administrators who both lost the authenticator** are not helped by the command: it
  works only while there is one. Keep a third way open: a second person with the role, on
  another phone.
- Somebody who lost the Telegram account too cannot use the link.

## Afterwards

The record of actions ("Audit log") says who made the link, or that it was made on the server,
and when the authenticator changed. It never holds a key or a link.
