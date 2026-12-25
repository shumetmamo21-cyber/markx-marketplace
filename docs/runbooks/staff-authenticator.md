# A staff member's password and authenticator (D-151, D-158)

**Tested** in pytest, through a real pipe, and in a browser journey. **Real world**: not used on a real
server yet, and no link was sent through the real bot yet.

## Changing them, when both are at hand

Every member of staff does it alone: staff area, "More" (on a computer: beside the page), "My
sign-in". A new password needs the old one and a code. A new authenticator needs the password
and a code from the old one, and counts only once a code from the new one was typed.

## Somebody forgot the password, lost the authenticator, or both

**Before anything: be sure that it is that person.** Call them on the number you know, not on one
that came with the request.

**There is another super administrator.** They open "Staff accounts", press "Lost the password or
the authenticator?" beside the name, say what was lost, read whom the link is for and confirm. For
both they first have to say that they have spoken with the person (PROVISIONAL P-158-1). The link
works once, for 24 hours. Give it to that person only.

**It is the only super administrator.** Whoever runs the server makes the link there:

```bash
cd /opt/markx
sudo infra/production/deploy.sh staff-authenticator
```

It asks, each question on a line of its own:

1. It names the only super administrator and the last four digits of the number. When that is
   not who asked you, stop.
2. **What was lost?** Type `authenticator`, `password` or `both`.
3. Only for `both`: whether you have spoken with the person. Type `spoken`.
4. Type `yes`, and then those four digits (or the email address, when the account has no
   number).
5. **Where to?** Type `telegram`: MarkX's bot sends the link to that person's own Telegram account, and
   it stands on no screen, in no file and in no log (PROVISIONAL P-158-2). Type `screen`: it stands on
   this screen and nowhere else; pass it on in a call or in a chat with that person, and clear the
   screen (`clear`). When the bot cannot write to the person, only `screen` is offered.

A wrong or missing answer makes no link. When Telegram does not take the message, or does not say so, the
link that was made opens nothing any more, also if a message arrived all the same: begin again. The person gets a message that a link was made. When they did
not ask for it, make another one at once and throw it away: a newer link ends the one before.

**Without a terminal** (another program runs the command for you) it works the same way: read a line,
write the answer with a line end. Choose `telegram` there: what is shown on a screen may be kept by
whatever carries it.

`staff-authenticator en` makes a link to the English page, when it is shown on the screen; what goes to
Telegram is in the person's own language. The command refuses when there is more than
one super administrator: then another one makes the link in the staff area.

## What the person does

They open the link and sign in with their own Telegram account. Then:

| What was lost | What they give | What they set up |
| --- | --- | --- |
| The authenticator | The staff password | A new authenticator |
| The password | A code from the authenticator | A new password |
| Both | Nothing more | A new authenticator and a new password, in one step |

Wrong tries are limited as at the staff sign-in. Afterwards every other phone and computer is signed
out, they are told in Telegram and by email, and they sign in to the staff area as ever.

## What it does not do

- **Two super administrators who both lost something** are not helped by the command: it works only
  while there is one. Keep a third way open: a second person with the role, on another phone.
- Somebody who lost the Telegram account too cannot use the link.

## Afterwards

The record of actions ("Audit log") says who made the link, or that it was made on the server, for
what, whether it went to Telegram or to a screen, and when the password or the authenticator changed. It
never holds a key, a password or a link.
