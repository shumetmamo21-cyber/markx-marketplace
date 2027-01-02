"""Every way an order can go, and every way it can end, read from the code (D-170).

An order is several shops' parts, and each part goes its own way: `orders/status.py` has the arrows,
and `orders/service.py`, `orders/aftercare.py` and `rider/service.py` say who may take which:

    placed            -> confirmed  the shop says yes (on the website, or in the bot)
                      -> declined   the shop says no (the same)
                      -> expired    nobody answered in thirty minutes of the shops' hours
                      -> cancelled  the buyer, or a guest by the link, before the answer
    confirmed         -> ready      packed; for something digital: its payment is written down
                      -> cancelled  the buyer (never a guest); or the clean-up, when nobody sent it
                                    in fourteen days, or nobody paid for something digital; or the
                                    shop, a week after "I have not received it"; or staff, when the
                                    buyer of something digital had asked them for help
    ready             -> out for delivery   by the shop or by staff, with a rider or without
                      -> delivered  collected: the buyer's code at the counter
                      -> cancelled  never sent, or never collected, in fourteen days
    out for delivery  -> delivered  the code at the door, typed by the shop or by the rider; or
                                    staff, when the buyer says that they got it
                      -> delivery failed    said by the shop, or by the rider on the link
    delivery failed   -> out for delivery   once more
                      -> returned   back on the shelf
                      -> delivered  staff, when the buyer says that they got it
    delivered         -> completed  the buyer says so, or after seventy-two hours
                      -> disputed   the buyer reports a problem
    disputed          -> completed  another piece, or a part of the money back, as shop and buyer
                                    agreed or staff decided; or staff: nothing to give back
                      -> refunded   all the money went back, with the goods or without them

A problem is settled by the two of them (D-176, `orders/settling.py`): the shop offers something, the
buyer says yes or no, the shop does it, the buyer says whether it is there. Whoever says nothing is
asked once more, and staff have what is left: "I do not agree", "no", silence, and what never came.

`paid` belongs to a later release and nothing moves there. After "failed", "returned" and "never sent"
the buyer is asked "Did you get it?"; staff decide about a "yes", also when the order is over: then it
is charged like any sale and keeps the name of its end.

Each function below is one such way as a story: it does something, and says until when it waits.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from play.book import Order, Part
from play.people import Refused, refused

if TYPE_CHECKING:
    from play.stage import Stage

Story = Iterator[datetime]
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Way:
    name: str
    play: Callable[[Stage], Story]
    # How many days it needs, at most; one that is long begins early, or is not in a short play.
    days: int
    group: str


WAYS: list[Way] = []


def way(name: str, *, days: int = 5, group: str = "brought") -> Callable[[Callable[..., Story]], Callable[..., Story]]:  # fmt: skip
    def keep(play: Callable[..., Story]) -> Callable[..., Story]:
        WAYS.append(Way(name, play, days, group))
        return play

    return keep


# -- pieces of stories ----------------------------------------------------------------------------


def _accepted(s: Stage, part: Part) -> Story:
    yield s.before_the_answer_is_due(part)
    s.acts.accepts(part, ready_by=s.acts.ready_day(part) if _is_made(part) else None)


def _is_made(part: Part) -> bool:
    return any(line.good.kind == "made" for line in part.lines)


def _packed(s: Stage, part: Part) -> Story:
    yield from _accepted(s, part)
    yield s.later(minutes=(40, 200))
    s.acts.packs(part)


def _on_its_way(s: Stage, part: Part) -> Story:
    yield from _packed(s, part)
    yield from _sent(s, part)


def _sent(s: Stage, part: Part) -> Story:
    yield s.later(minutes=(15, 90))
    if part.method == "partner_courier":
        s.acts.staff_send(part, s.rider())
    else:
        s.acts.sends(part, s.rider() if s.sometimes(3) else None)


def _at_the_door(s: Stage, part: Part) -> Story:
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part, s.a_method())


def _ends_well(s: Stage, part: Part) -> Story:
    """The buyer says that it is right, or says nothing for three days; some rate it."""
    if part.order.buyer is None or s.sometimes(2):
        yield s.after_the_window(part)
    else:
        yield s.later(hours=(1, 30))
        if part.status == "delivered":  # of two shops the second may be done by now
            s.acts.is_happy(part)
    if part.order.buyer is not None and s.sometimes(2):
        yield s.later(hours=(1, 20))
        s.acts.rates(part, s.stars(), s.stars())


def _one(order: Order) -> Part:
    (part,) = order.parts
    return part


# -- brought to the door --------------------------------------------------------------------------


@way("brought, the buyer says it is right", days=2)
def _brought(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _at_the_door(s, part)
    yield s.later(hours=(1, 20))
    s.acts.is_happy(part)
    yield s.later(hours=(1, 8))
    s.acts.rates(part, s.stars(), s.stars())


@way("brought, the buyer says nothing", days=5)
def _brought_silent(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _at_the_door(s, part)
    yield s.after_the_window(part)


@way("brought, and paid a day and more after it was done", days=6)
def _paid_late(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    yield s.after_the_window(part)
    yield s.later(hours=(2, 20))
    s.acts.writes_payment(part, "bank_transfer")


@way("brought, the buyer has lost the phone and confirms by phone", days=6)
def _lost_phone(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    if s.sometimes(2):
        # The rider went back first.
        s.acts.could_not_deliver(part)
        yield s.next_day("9:35")
    s.acts.confirms_by_phone(part)
    s.acts.writes_payment(part, s.a_method())
    yield from _ends_well(s, part)


@way("collected, the buyer has lost the phone and confirms by phone", days=5, group="collected")
def _lost_phone_at_the_counter(s: Stage) -> Story:
    part = _one(s.order("collected"))
    yield from _packed(s, part)
    yield s.later(hours=(1, 5))
    s.acts.confirms_by_phone(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("a guest has lost the phone and confirms by phone", days=5, group="guest")
def _guest_lost_phone(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    s.acts.confirms_by_phone(part)
    s.acts.writes_payment(part)
    yield s.after_the_window(part)


@way("brought by a rider with the link", days=5)
def _by_rider(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _packed(s, part)
    rider = s.rider()
    s.acts.sends(part, rider)
    yield s.later(minutes=(5, 20))
    token = s.acts.link_for_rider(part, rider)
    s.acts.rider_looks(part, rider, token)
    yield s.later(minutes=(20, 90))
    s.acts.rider_hands_over(part, rider, token)
    yield s.later(minutes=(20, 90))
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("the rider finds nobody, and goes again", days=6)
def _rider_twice(s: Stage) -> Story:
    part = _one(s.order("brought", shop_has="telegram"))
    yield from _packed(s, part)
    rider = s.rider()
    s.acts.sends(part, rider)
    yield s.later(minutes=(5, 20))
    token = s.acts.link_for_rider(part, rider)
    yield s.later(minutes=(20, 90))
    s.acts.rider_could_not(part, rider, token)
    yield s.later(minutes=(60, 180))
    s.acts.sends_same_rider(part, rider)
    yield s.later(minutes=(10, 40))
    s.acts.rider_hands_over(part, rider, s.acts.link_for_rider(part, rider))
    yield s.later(minutes=(5, 40))
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("it did not work, and another rider brings it", days=7)
def _second_try(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.next_day("10:10")
    s.acts.sends(part, s.rider())
    yield s.later(minutes=(40, 100))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("it did not work, and goes back to the shop", days=4)
def _back_to_the_shop(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    if s.sometimes(2):
        yield s.later(minutes=(20, 100))
        s.acts.says_whether_it_came(part, False)
    yield s.next_day("11:20")
    s.acts.takes_back(part)


@way("the shop says it did not work, the buyer has it, staff say delivered", days=7)
def _failed_but_there(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.later(minutes=(20, 200))
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("9:40")
    s.acts.decides_delivered(part, True)
    yield s.after_the_window(part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part)


@way("the shop says it did not work, the buyer says it came, staff say no", days=5)
def _failed_and_not_there(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.later(minutes=(20, 100))
    s.acts.says_whether_it_came(part, True)
    yield s.later(minutes=(20, 100))
    s.acts.writes(part, "staff")
    yield s.next_day("9:40")
    s.acts.decides_delivered(part, False)
    yield s.later(minutes=(60, 200))
    s.acts.takes_back(part)


@way("it went back, the buyer has it all the same, staff say delivered", days=6)
def _returned_but_there(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.next_day("10:20")
    s.acts.takes_back(part)
    yield s.later(minutes=(30, 200))
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("9:50")
    s.acts.decides_delivered(part, True)


@way("on the road for two days, the buyer has it, staff say delivered", days=8)
def _long_road(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(hours=(50, 60))
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("9:45")
    s.acts.decides_delivered(part, True)
    yield s.after_the_window(part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part)


@way("on the road for two days, not there yet, then it comes", days=8)
def _long_road_then_there(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(hours=(50, 60))
    s.acts.says_whether_it_came(part, False)
    yield s.later(hours=(3, 10))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("the shop says no", days=1)
def _says_no(s: Stage) -> Story:
    part = _one(s.order("any"))
    yield s.before_the_answer_is_due(part)
    s.acts.declines(part)


@way("nobody in the shop answers", days=2)
def _no_answer(s: Stage) -> Story:
    part = _one(s.order("any"))
    yield s.when_the_answer_was_due(part)
    s.acts.looks(part)


@way("the buyer cancels before the answer", days=1)
def _cancels_early(s: Stage) -> Story:
    part = _one(s.order("any"))
    yield s.later(minutes=(2, 9))
    s.acts.cancels(part)


@way("the buyer cancels after the shop said yes", days=2)
def _cancels_late(s: Stage) -> Story:
    part = _one(s.order("any"))
    yield from _accepted(s, part)
    yield s.later(minutes=(10, 90))
    s.acts.cancels(part)


@way("said yes to, and never packed", days=17)
def _never_packed(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _accepted(s, part)
    yield s.after_fourteen_days(part)
    s.acts.looks(part)


@way("said yes to and forgotten, and the buyer cancels when it is late", days=4)
def _late_and_cancelled(s: Stage) -> Story:
    part = _one(s.order("brought", method="seller_rider"))
    yield from _packed(s, part)
    s.acts.may_not_cancel(part)
    while not s.book.is_late(part, s.book.now()):
        yield s.next_day("12:20")
    s.acts.looks(part)
    s.acts.cancels(part)


@way("packed, and never sent", days=17)
def _never_sent(s: Stage) -> Story:
    part = _one(s.order("brought", method="seller_rider"))
    yield from _packed(s, part)
    yield s.after_fourteen_days(part)
    if s.sometimes(2):
        s.acts.says_whether_it_came(part, False)


@way("never marked as sent, the buyer has it, staff say delivered", days=19)
def _never_marked_but_there(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _packed(s, part)
    yield s.after_fourteen_days(part)
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("10:10")
    s.acts.decides_delivered(part, True)


@way("a problem, and nothing to give back", days=6)
def _problem_no_action(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _at_the_door(s, part)
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "not_as_described")
    yield s.later(minutes=(30, 200))
    s.acts.shop_answers_problem(part)
    yield s.later(minutes=(10, 60))
    s.acts.buyer_adds_to_problem(part)
    yield s.next_day("9:55")
    s.acts.decides_problem(part, money_back=False)


@way("a problem, the money and the goods go back", days=6)
def _problem_goods_back(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _at_the_door(s, part)
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "wrong_item")
    yield s.next_day("9:55")
    s.acts.decides_problem(part, money_back=True, goods_back=True)
    yield s.later(hours=(3, 30))
    s.acts.goods_are_good(part)


@way("a problem, the money goes back and the goods do not", days=6)
def _problem_goods_gone(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    yield s.later(hours=(1, 10))
    s.acts.reports_problem(part)
    if s.sometimes(2):
        s.acts.writes_payment(part)
    yield s.next_day("9:55")
    s.acts.decides_problem(part, money_back=True, goods_back=False)


# -- a problem that the two of them settle (D-176) ------------------------------------------------


def _received(s: Stage, part: Part) -> Story:
    yield from _at_the_door(s, part)
    yield s.later(hours=(1, 20))


def _a_part_of(part: Part) -> int:
    """About a third of the price, and never a round one."""
    return max(1, part.items // 3 - 17)


@way("a problem, a part of the money back, as they agreed", days=6)
def _problem_part(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "damaged", wish="part_back", pieces=1)
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(1, 20))
    s.acts.shop_did_it(part)
    yield s.later(hours=(1, 20))
    s.acts.says_it_is_there(part, True)
    yield s.later(hours=(1, 8))
    s.acts.rates(part, s.stars(), s.stars())


@way("a problem, another piece, and the buyer says nothing more", days=8)
def _problem_piece(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "wrong_item", wish="another_piece", pieces=1)
    yield s.later(hours=(1, 20))
    if not s.acts.another_piece_is_there(part):
        refused(lambda: s.acts.shop_offers(part, "another_piece"), "no_piece_left")
        s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    else:
        # First a part of the money, and then the shop thinks better of it.
        s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
        s.acts.shop_offers(part, "another_piece")
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(1, 20))
    s.acts.shop_did_it(part)
    yield s.later(hours=(3 * 24 + 1, 3 * 24 + 4))
    s.acts.looks(part)
    if part.problem is not None and part.problem.way == "another_piece":
        # The wrong one is with the shop again, and good to sell (D-185).
        yield s.later(hours=(1, 8))
        s.acts.goods_are_good(part)


@way("a problem, all of it back, and the goods are good again", days=7)
def _problem_all_back(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "does_not_fit", wish="all_back")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "all_back", goods_back=True)
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(1, 20))
    # The buyer has it before the shop says so.
    s.acts.says_it_is_there(part, True)
    yield s.later(hours=(1, 20))
    s.acts.goods_are_good(part)


@way("a problem, the shop does not agree, and staff find a way", days=8)
def _problem_disagrees(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "not_as_described")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "none")
    yield s.next_day("10:35")
    s.acts.decides_problem(part, money_back=False, a_part=_a_part_of(part), happened=False)
    yield s.later(hours=(1, 20))
    s.acts.shop_did_it(part)
    yield s.later(hours=(1, 10))
    s.acts.says_it_is_there(part, False)
    yield s.later(hours=(1, 10))
    s.acts.says_it_is_there(part, True)


@way("a problem, the shop says nothing, and staff decide", days=8)
def _problem_silent_shop(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "other")
    yield s.later(hours=(49, 54))
    s.acts.looks(part)
    yield s.next_day("10:45")
    s.acts.decides_problem(part, money_back=True)


@way("a problem, the buyer says no, and nothing is given back", days=6)
def _problem_no(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "damaged", wish="all_back")
    yield s.later(hours=(1, 20))
    if s.acts.another_piece_is_there(part):
        s.acts.shop_offers(part, "another_piece")
    else:
        s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, False)
    yield s.next_day("10:55")
    s.acts.decides_problem(part, money_back=False)


@way("a problem, they agree, the shop does nothing, and staff say that the sale stands", days=9)
def _problem_not_done(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "not_as_described")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(5 * 24 + 1, 5 * 24 + 6))
    s.acts.looks(part)
    yield s.next_day("11:15")
    s.acts.decides_problem(part, money_back=False)


@way("a problem, the buyer does not answer the offer, and staff decide", days=8)
def _problem_silent_buyer(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _received(s, part)
    s.acts.reports_problem(part, "damaged")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "all_back")
    yield s.later(hours=(3 * 24 + 1, 3 * 24 + 4))
    s.acts.looks(part)
    yield s.next_day("11:05")
    s.acts.decides_problem(part, money_back=True, goods_back=False)


@way("the code is typed wrongly until it is locked, and staff give a new one", days=5)
def _locked_code(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(30, 120))
    while s.acts.types_wrong_code(part) != "handover_code_locked":
        pass
    yield s.later(minutes=(5, 30))
    s.acts.new_code(part)
    yield s.later(minutes=(5, 30))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("done, and the fee is taken back later", days=8)
def _fee_back(s: Stage) -> Story:
    part = _one(s.order("brought", pays_fee=True))
    yield from _at_the_door(s, part)
    yield s.later(hours=(2, 20))
    s.acts.is_happy(part)
    yield s.next_day("11:40")
    s.acts.takes_fee_back(part)


@way("staff ask both what happened, both answer, staff say delivered", days=7)
def _they_talk(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.later(minutes=(20, 100))
    s.acts.says_whether_it_came(part, True)
    for who in ("staff", "buyer", "shop"):
        yield s.later(minutes=(12, 60))
        s.acts.writes(part, who)
    yield s.next_day("9:40")
    s.acts.decides_delivered(part, True)
    yield s.after_the_window(part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part)


@way("staff send it with a rider of theirs", days=5)
def _staff_send(s: Stage) -> Story:
    part = _one(s.order("brought", method="partner_courier"))
    yield from _packed(s, part)
    rider = s.rider()
    yield s.later(minutes=(10, 60))
    s.acts.staff_send(part, rider)
    token = s.acts.link_for_rider(part, rider, by_staff=True)
    yield s.later(minutes=(20, 100))
    s.acts.rider_hands_over(part, rider, token)
    yield s.later(minutes=(10, 60))
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("from two shops, both bring it", days=6)
def _two_shops(s: Stage) -> Story:
    order = s.order("two shops")
    for part in order.parts:
        yield from _accepted(s, part)
    for part in order.parts:
        yield s.later(minutes=(20, 90))
        s.acts.packs(part)
    for part in order.parts:
        yield s.later(minutes=(5, 30))
        s.acts.staff_send(part, s.rider()) if part.method == "partner_courier" else s.acts.sends(part)  # fmt: skip
    for part in order.parts:
        yield s.later(minutes=(20, 60))
        s.acts.types_code(part)
        s.acts.writes_payment(part)
    for part in order.parts:
        yield from _ends_well(s, part)


@way("from two shops, one says no", days=6)
def _two_shops_one_no(s: Stage) -> Story:
    order = s.order("two shops")
    first, second = order.parts
    yield s.before_the_answer_is_due(first)
    s.acts.declines(first)
    s.acts.accepts(second)
    yield s.later(minutes=(40, 200))
    s.acts.packs(second)
    yield s.later(minutes=(15, 90))
    s.acts.staff_send(second, s.rider()) if second.method == "partner_courier" else s.acts.sends(second)  # fmt: skip
    yield s.later(minutes=(30, 120))
    s.acts.types_code(second)
    s.acts.writes_payment(second)
    yield from _ends_well(s, second)


# -- to another town (D-180) ----------------------------------------------------------------------


def _sent_far(s: Stage, part: Part) -> Story:
    """The shop writes with whom it goes, a number and the day; within its own town as ever."""
    if not part.says_the_day:
        yield from _sent(s, part)
        return
    yield s.later(minutes=(15, 90))
    s.acts.sends_away(part, s.the_day(part), s.rider())


def _far(s: Stage, part: Part) -> Story:
    yield from _packed(s, part)
    yield from _sent_far(s, part)


def _there_and_paid(s: Stage, part: Part) -> Story:
    """The buyer looks at it where it arrives, pays by phone, and tells the shop the code."""
    yield s.when_it_arrives(part)
    s.acts.types_code(part)
    s.acts.writes_payment(part, "telebirr" if part.method == "transport" else s.a_method())


@way("to another town by bus, the code by phone", days=10, group="another town")
def _by_bus(s: Stage) -> Story:
    part = _one(s.order("brought", method="transport", far=True))
    yield from _far(s, part)
    yield from _there_and_paid(s, part)
    yield from _ends_well(s, part)


@way("to another town with the shop's own driver", days=8, group="another town")
def _own_driver(s: Stage) -> Story:
    part = _one(s.order("brought", method="seller_rider", far=True))
    yield from _packed(s, part)
    yield s.later(minutes=(15, 90))
    driver = s.rider()
    s.acts.sends_away(part, s.the_day(part), driver)
    token = s.acts.link_for_rider(part, driver)
    # The link works for as many days as the way takes.
    yield s.when_it_arrives(part)
    s.acts.rider_hands_over(part, driver, token)
    yield s.later(minutes=(5, 60))
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("to another town, late, not there yet, then it comes", days=13, group="another town")
def _far_and_late(s: Stage) -> Story:
    part = _one(s.order("brought", far=True))
    yield from _far(s, part)
    yield s.when_it_arrives(part)
    s.acts.looks(part)  # nobody asks on that day
    yield s.when_it_is_late(part)
    s.acts.says_whether_it_came(part, False)
    yield s.later(hours=(3, 10))
    s.acts.types_code(part)
    s.acts.writes_payment(part, "bank_transfer")
    yield from _ends_well(s, part)


@way("to another town, late, the buyer has it, staff say delivered", days=14, group="another town")
def _far_and_there(s: Stage) -> Story:
    part = _one(s.order("brought", method="transport", far=True))
    yield from _far(s, part)
    yield s.when_it_is_late(part)
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("9:45")
    s.acts.decides_delivered(part, True)
    yield s.after_the_window(part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part, "telebirr")


@way("to another town, nobody fetches it, another day, then it is there", days=14, group="another town")  # fmt: skip
def _far_twice(s: Stage) -> Story:
    part = _one(s.order("brought", far=True))
    yield from _far(s, part)
    yield s.when_it_arrives(part)
    s.acts.could_not_deliver(part)
    yield s.next_day("10:10")
    s.acts.sends_away(part, s.the_day(part), s.rider())
    yield from _there_and_paid(s, part)
    yield from _ends_well(s, part)


@way("to another town, it did not work, and comes back", days=11, group="another town")
def _far_and_back(s: Stage) -> Story:
    part = _one(s.order("brought", far=True))
    yield from _far(s, part)
    yield s.when_it_arrives(part)
    s.acts.could_not_deliver(part)
    yield s.later(hours=(50, 60))  # longer than within one town: it is on its way back
    s.acts.takes_back(part)


@way("from two shops, one near and one in another town", days=12, group="another town")
def _near_and_far(s: Stage) -> Story:
    order = s.order("near and far")
    near, far = sorted(order.parts, key=lambda part: part.far)
    for part in (near, far):
        yield from _accepted(s, part)
    for part in (near, far):
        yield s.later(minutes=(20, 90))
        s.acts.packs(part)
    yield from _sent(s, near)
    yield s.later(minutes=(5, 30))
    s.acts.sends_away(far, s.the_day(far), s.rider())
    yield s.later(minutes=(20, 60))
    s.acts.types_code(near)
    s.acts.writes_payment(near)
    yield from _there_and_paid(s, far)
    for part in (near, far):
        yield from _ends_well(s, part)


@way("to another town, a problem, another piece comes the same way", days=22, group="another town")
def _far_other_piece(s: Stage) -> Story:
    part = _one(s.order("brought", method="transport", far=True))
    yield from _far(s, part)
    yield from _there_and_paid(s, part)
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "wrong_item", wish="another_piece", pieces=1)
    yield s.later(hours=(1, 20))
    there = s.acts.another_piece_is_there(part)
    if there:
        s.acts.shop_offers(part, "another_piece")
    else:
        s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    # Five days within one town; here the way comes on top, and nobody has said a word yet.
    yield s.later(hours=(5 * 24 + 1, 5 * 24 + 6))
    s.acts.looks(part)
    s.acts.shop_did_it(part)
    # Silence counts once the other piece has had time to come.
    way_ = (part.hours or 0) if there else 0
    yield s.later(hours=(3 * 24 + 1 + way_, 3 * 24 + 4 + way_))
    s.acts.looks(part)


@way("to another town, a problem, the shop does nothing for five days and the way", days=20, group="another town")  # fmt: skip
def _far_not_done(s: Stage) -> Story:
    part = _one(s.order("brought", method="transport", far=True))
    yield from _far(s, part)
    yield from _there_and_paid(s, part)
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "damaged")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "all_back", goods_back=True)
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    late = 5 * 24 + (part.hours or 0)
    yield s.later(hours=(late + 1, late + 6))
    s.acts.looks(part)
    yield s.next_day("11:15")
    s.acts.decides_problem(part, money_back=True, goods_back=True)
    yield s.later(hours=(3, 30))
    s.acts.goods_are_good(part)


@way("to another town, the shop asks more while somebody is at the checkout", days=10, group="another town")  # fmt: skip
def _price_of_the_way_changes(s: Stage) -> Story:
    good = s.good("brought", method="transport", far=True)
    buyer = s.buyer(good.price, s.homes_for(good, method="transport", far=True))
    home = s.market.homes[buyer.name]
    s.acts.fills_cart(buyer, [(good, 1)])
    body = {
        "address_id": s.market.addresses[buyer.name],
        "deliveries": [{"store_slug": good.shop.slug, "method": "transport"}],
    }
    read = buyer.browser.post("/checkout/quote", body)
    old = s.acts.way_to(home, [good], "transport")
    yield s.later(minutes=(1, 3))
    with s.acts.asks_more(good.shop, by=1_025, days=1):
        assert s.acts.way_to(home, [good], "transport") != old
        refused(
            lambda: s.acts.order(
                buyer, [(good, 1)], "transport", cart=False, quoted=good.price + old.fee, read=read
            ),
            "delivery_changed",
        )
        part = _one(s.acts.order(buyer, [(good, 1)], "transport", cart=False))
    # It asks what it asked before; this order keeps what its buyer read.
    yield from _far(s, part)
    yield from _there_and_paid(s, part)


@way("a guest in another town, by bus", days=10, group="guest")
def _guest_far(s: Stage) -> Story:
    order = s.guest_order(far=True)
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_by_email(order)
    yield from _far(s, part)
    yield from _there_and_paid(s, part)
    yield from _ends_well(s, part)


# -- collected at the shop ------------------------------------------------------------------------


@way("collected, the code at the counter", days=5, group="collected")
def _collected(s: Stage) -> Story:
    part = _one(s.order("collected"))
    yield from _packed(s, part)
    yield s.later(hours=(1, 5))
    s.acts.types_code(part)
    s.acts.writes_payment(part, s.a_method())
    yield from _ends_well(s, part)


@way("packed for collection, and nobody comes", days=17, group="collected")
def _never_collected(s: Stage) -> Story:
    part = _one(s.order("collected"))
    yield from _packed(s, part)
    yield s.after_fourteen_days(part)
    if s.sometimes(2):
        s.acts.says_whether_it_came(part, False)


@way("collected, then a problem, the goods go back", days=5, group="collected")
def _collected_problem(s: Stage) -> Story:
    part = _one(s.order("collected"))
    yield from _packed(s, part)
    yield s.later(hours=(1, 5))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "suspected_fake")
    yield s.next_day("10:05")
    s.acts.decides_problem(part, money_back=True, goods_back=True)
    yield s.later(hours=(3, 30))
    s.acts.goods_are_good(part)


@way("to be collected, the shop says no", days=1, group="collected")
def _collected_no(s: Stage) -> Story:
    part = _one(s.order("collected"))
    yield s.before_the_answer_is_due(part)
    s.acts.declines(part)


@way("to be collected, the buyer cancels", days=2, group="collected")
def _collected_cancelled(s: Stage) -> Story:
    part = _one(s.order("collected"))
    if s.sometimes(2):
        yield from _accepted(s, part)
    yield s.later(minutes=(3, 9))
    s.acts.cancels(part)


# -- made to order --------------------------------------------------------------------------------


@way("made to order, and brought", days=14, group="made to order")
def _made(s: Stage) -> Story:
    part = _one(s.order("made"))
    yield from _accepted(s, part)
    yield s.on_the_ready_day(part)
    s.acts.packs(part)
    yield s.later(minutes=(15, 90))
    s.acts.sends(part, s.rider())
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("made to order, and collected", days=14, group="made to order")
def _made_collected(s: Stage) -> Story:
    part = _one(s.order("made", method="shop_collection"))
    yield from _accepted(s, part)
    yield s.on_the_ready_day(part)
    s.acts.packs(part)
    yield s.later(minutes=(30, 200))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("made to order together with something from the shelf", days=14, group="made to order")
def _made_and_shelf(s: Stage) -> Story:
    part = _one(s.order("made and shelf"))
    yield from _accepted(s, part)
    yield s.on_the_ready_day(part)
    s.acts.packs(part)
    yield s.later(minutes=(15, 90))
    s.acts.sends(part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("made to order, and never ready", days=26, group="made to order")
def _made_never(s: Stage) -> Story:
    part = _one(s.order("made"))
    yield from _accepted(s, part)
    yield s.after_fourteen_days(part)
    s.acts.looks(part)


@way("made to order, the shop says no", days=1, group="made to order")
def _made_no(s: Stage) -> Story:
    part = _one(s.order("made"))
    yield s.before_the_answer_is_due(part)
    s.acts.declines(part)


@way("made to order, the buyer cancels", days=3, group="made to order")
def _made_cancelled(s: Stage) -> Story:
    part = _one(s.order("made"))
    yield from _accepted(s, part)
    yield s.later(hours=(1, 20))
    s.acts.cancels(part)


@way("made to order, brought, did not work, went back", days=12, group="made to order")
def _made_back(s: Stage) -> Story:
    part = _one(s.order("made"))
    yield from _accepted(s, part)
    yield s.on_the_ready_day(part)
    s.acts.packs(part)
    yield s.later(minutes=(15, 90))
    s.acts.sends(part, s.rider())
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.next_day("10:40")
    s.acts.takes_back(part)


# -- digital --------------------------------------------------------------------------------------


def _bought_digital(s: Stage, what: str) -> Story:
    part = _one(s.order(what))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(minutes=(5, 90))
    s.acts.writes_payment(part, "telebirr")
    s.acts.opens_what_was_bought(part)
    yield from _ends_well(s, part)


@way("a file, paid and opened", days=5, group="digital")
def _file(s: Stage) -> Story:
    yield from _bought_digital(s, "file")


@way("a licence key, paid and shown", days=5, group="digital")
def _key(s: Stage) -> Story:
    yield from _bought_digital(s, "key")


@way("a link, paid and opened", days=5, group="digital")
def _link(s: Stage) -> Story:
    yield from _bought_digital(s, "link")


@way("digital, the shop finds the money by itself", days=5, group="digital")
def _digital_unasked(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part, "bank_transfer")
    yield from _ends_well(s, part)


@way("digital, not received, said again, then received", days=5, group="digital")
def _digital_corrected(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(minutes=(5, 60))
    s.acts.did_not_get_money(part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(minutes=(5, 60))
    s.acts.writes_payment(part, "telebirr")
    yield from _ends_well(s, part)


@way("digital, never received, and the shop ends it", days=10, group="digital")
def _digital_shop_ends(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(minutes=(5, 60))
    s.acts.did_not_get_money(part)
    yield s.later(hours=(7 * 24 + 1, 7 * 24 + 6))
    s.acts.shop_ends_unpaid(part)


@way("digital, the shop is silent, staff look, then it is there", days=8, group="digital")
def _digital_help(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(hours=(25, 30))
    s.acts.asks_for_help(part)
    yield s.next_day("10:15")
    s.acts.looks_at_report(part)
    yield s.later(hours=(1, 5))
    s.acts.writes_payment(part, "telebirr")
    yield from _ends_well(s, part)


@way("digital, the buyer asks for help, and staff end it", days=4, group="digital")
def _digital_staff_end(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.says_paid(part)
    yield s.later(minutes=(5, 60))
    s.acts.did_not_get_money(part)
    yield s.later(minutes=(5, 60))
    s.acts.asks_for_help(part)
    yield s.next_day("10:25")
    s.acts.ends_reported(part)


@way("digital, never paid", days=17, group="digital")
def _digital_unpaid(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.after_fourteen_days(part)
    s.acts.looks(part)


@way("digital, the buyer cancels", days=2, group="digital")
def _digital_cancelled(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(5, 60))
    s.acts.cancels(part)


@way("digital, the shop says no", days=1, group="digital")
def _digital_no(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield s.before_the_answer_is_due(part)
    s.acts.declines(part)


@way("digital, nobody answers", days=2, group="digital")
def _digital_no_answer(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield s.when_the_answer_was_due(part)
    s.acts.looks(part)


@way("digital, then a problem, the money goes back", days=5, group="digital")
def _digital_problem(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part, "telebirr")
    yield s.later(hours=(1, 20))
    s.acts.reports_problem(part, "other")
    yield s.next_day("10:05")
    s.acts.decides_problem(part, money_back=True, goods_back=False)


@way("digital, the key does not work, and another one does", days=5, group="digital")
def _digital_another_key(s: Stage) -> Story:
    part = _one(s.order("digital"))
    yield from _accepted(s, part)
    yield s.later(minutes=(20, 200))
    s.acts.writes_payment(part, "telebirr")
    yield s.later(hours=(1, 20))
    key = part.lines[0].good.kind == "key"
    s.acts.reports_problem(
        part, "key_does_not_work" if key else "file_does_not_open", wish="another_piece"
    )
    yield s.later(hours=(1, 10))
    # The listing has no other file here: then a part of the money.
    s.acts.shop_offers(
        part, "another_piece" if key else "part_back", amount=0 if key else _a_part_of(part)
    )
    yield s.later(hours=(1, 10))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(1, 10))
    s.acts.shop_did_it(part)
    yield s.later(hours=(1, 10))
    s.acts.says_it_is_there(part, True)


# -- a guest --------------------------------------------------------------------------------------


@way("a guest, a problem, a part of the money back", days=6, group="guest")
def _guest_problem(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_by_email(order)
    yield from _received(s, part)
    s.acts.reports_problem(part, "damaged", wish="part_back", pieces=1)
    yield s.later(minutes=(5, 60))
    s.acts.buyer_adds_to_problem(part)
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "part_back", amount=_a_part_of(part))
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(1, 20))
    s.acts.shop_did_it(part)
    yield s.later(hours=(1, 20))
    s.acts.says_it_is_there(part, True)


@way("a guest, a problem, and the shop does what it promised late", days=10, group="guest")
def _guest_problem_late(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield from _received(s, part)
    s.acts.reports_problem(part, "wrong_item", wish="all_back")
    yield s.later(hours=(1, 20))
    s.acts.shop_offers(part, "all_back")
    yield s.later(hours=(1, 20))
    s.acts.answers_offer(part, True)
    yield s.later(hours=(5 * 24 + 1, 5 * 24 + 6))
    s.acts.looks(part)
    s.acts.shop_did_it(part)
    yield s.later(hours=(1, 20))
    s.acts.says_it_is_there(part, True)


@way("a guest, brought", days=5, group="guest")
def _guest(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield from _at_the_door(s, part)
    yield from _ends_well(s, part)


@way("a guest picks it up at the shop", days=5, group="guest")
def _guest_collects(s: Stage) -> Story:
    order = s.guest_order(collected=True)
    part = _one(order)
    yield s.later(minutes=(1, 2))
    if s.sometimes(2):
        s.acts.keeps_by_email(order)
    yield from _packed(s, part)
    where = s.acts.where_to_fetch(part)
    assert where["address"], where
    # Every shop that has said its hours, and not the one from before there were any (D-171).
    assert (where["week"] is not None) == part.shop.says_hours, where
    yield s.later(hours=(1, 5))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("a guest keeps it by email", days=5, group="guest")
def _guest_email(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_by_email(order)
    yield from _at_the_door(s, part)
    yield from _ends_well(s, part)


@way("a guest typed a wrong address, and corrects it", days=5, group="guest")
def _guest_wrong_address(s: Stage) -> Story:
    """Whoever got the first email sees the order and the code, until the guest corrects the address
    or they say themselves that it is not theirs. Then that link is over, and the code a new one."""
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    if not s.acts.types_a_wrong_address(order):
        yield from _at_the_door(s, part)
        yield from _ends_well(s, part)
        return
    yield from _packed(s, part)
    yield s.later(minutes=(12, 30))
    old = s.acts.code_of(part)
    letter = s.acts.opens_the_letter(order)
    # Every second one says so themselves, the first one too.
    if letter is not None and sum(one.stranger is not None for one in s.book.orders) % 2:
        opens, not_mine = letter
        not_mine()
        s.book.address_was_wrong(order)
        s.acts.link_has_ended(order, opens, old)
        old = s.acts.code_of(part)
        yield s.later(minutes=(3, 10))
    s.acts.corrects_address(order)
    if letter is not None:
        s.acts.link_has_ended(order, letter[0], old)
    yield from _sent(s, part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("a guest keeps it in Telegram", days=5, group="guest")
def _guest_telegram(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_in_telegram(order)
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.next_day("10:35")
    s.acts.staff_send(part, s.rider()) if part.method == "partner_courier" else s.acts.sends(part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part)
    yield from _ends_well(s, part)


@way("a guest cancels before the answer", days=1, group="guest")
def _guest_cancels(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield s.later(minutes=(2, 9))
    s.acts.cancels(part)


@way("a guest, the shop says no", days=1, group="guest")
def _guest_no(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_by_email(order)
    yield s.before_the_answer_is_due(part)
    s.acts.declines(part)


@way("a guest, nobody answers", days=2, group="guest")
def _guest_no_answer(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_in_telegram(order)
    yield s.when_the_answer_was_due(part)
    s.acts.looks(part)


@way("a guest, it did not work, the guest has it, staff say delivered", days=7, group="guest")
def _guest_failed_there(s: Stage) -> Story:
    order = s.guest_order()
    part = _one(order)
    yield s.later(minutes=(1, 2))
    s.acts.keeps_by_email(order)
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.later(minutes=(20, 100))
    s.acts.says_whether_it_came(part, True)
    yield s.next_day("9:40")
    s.acts.decides_delivered(part, True)
    yield s.after_the_window(part)
    s.acts.writes_payment(part)


@way("a guest, never sent", days=17, group="guest")
def _guest_never_sent(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield from _accepted(s, part)
    yield s.after_fourteen_days(part)
    s.acts.looks(part)


@way("a guest, it goes back to the shop", days=4, group="guest")
def _guest_back(s: Stage) -> Story:
    part = _one(s.guest_order())
    yield from _on_its_way(s, part)
    yield s.later(minutes=(60, 200))
    s.acts.could_not_deliver(part)
    yield s.next_day("11:20")
    s.acts.takes_back(part)


# -- what meets -----------------------------------------------------------------------------------


@way("two want the last piece", days=5, group="what meets")
def _last_piece(s: Stage) -> Story:
    good = s.good("brought", free=1, people=2)
    homes = s.homes_for(good, people=2)
    first = s.buyer(good.price, homes)
    home = s.market.homes[first.name]
    second = s.buyer(good.price, [home])
    method = s.method_of(good, home)
    for one in (first, second):
        s.acts.fills_cart(one, [(good, 1)])
    won, lost = s.at_once(
        lambda: s.acts.order(first, [(good, 1)], method, cart=False, book=False),
        lambda: s.acts.order(second, [(good, 1)], method, cart=False, book=False),
    )
    orders = [one for one in (won, lost) if isinstance(one, Order)]
    noes = [one for one in (won, lost) if isinstance(one, Refused)]
    assert len(orders) == len(noes) == 1, (won, lost)
    assert noes[0].code in ("out_of_stock", "cart_has_problems", "cart_not_orderable"), noes[0]
    s.acts.book.placed(orders[0])
    loser = second if orders[0].buyer is first else first
    loser.browser.do("DELETE", "/cart")
    s.taken.discard(loser.name)
    yield from _at_the_door(s, _one(orders[0]))


@way("the price changes while somebody is at the checkout", days=5, group="what meets")
def _price_changes(s: Stage) -> Story:
    good = s.good("brought")
    buyer = s.buyer(good.price + 1_050, s.homes_for(good))
    method = s.method_of(good, s.market.homes[buyer.name])
    s.acts.fills_cart(buyer, [(good, 1)])
    old = good.price
    fee = s.fee_of(good, buyer, method)
    yield s.later(minutes=(1, 3))
    s.acts.new_price(good, old + 1_050)
    refused(
        lambda: s.acts.order(buyer, [(good, 1)], method, cart=False, quoted=old + fee),
        "price_changed",
    )
    buyer.browser.post("/cart/accept-changes")
    part = _one(s.acts.order(buyer, [(good, 1)], method, cart=False))
    yield from _at_the_door(s, part)


@way("the shop and staff send it at the same moment", days=5, group="what meets")
def _both_send(s: Stage) -> Story:
    part = _one(s.order("brought"))
    yield from _packed(s, part)
    rider = s.rider()
    named = s.acts._named(part, rider)
    done = s.at_once(
        lambda: s.acts._shop(part, "dispatch", named),
        lambda: s.acts._staff(part, "dispatch", named),
    )
    noes = [one for one in done if isinstance(one, Refused)]
    assert [no.code for no in noes] == ["order_move_not_allowed"], done
    s.acts.book.sent(part)
    s.acts.looks(part)
    yield s.later(minutes=(30, 100))
    s.acts.types_code(part)
    s.acts.writes_payment(part)


@way("the shop says yes while the buyer cancels", days=5, group="what meets")
def _yes_and_cancel(s: Stage) -> Story:
    part = _one(s.order("brought", method="seller_rider"))
    yield s.later(minutes=(2, 9))
    s.acts._may_know_each_other(part)
    s.at_once(lambda: s.acts._shop(part, "confirm"), lambda: s.acts._buyer(part, "cancel"))
    seen = s.acts.page(part)
    # Whoever was first, the buyer may cancel until it is packed: so it ends as cancelled.
    assert seen["status"] == "cancelled", seen["status"]
    if any(event["to_status"] == "confirmed" for event in seen["events"]):
        s.acts.book.confirmed(part)
    s.acts.book.cancelled(part)
    s.acts.looks(part)


@way("a press in Telegram comes twice", days=5, group="what meets")
def _press_twice(s: Stage) -> Story:
    part = _one(s.order("brought", shop_has="telegram"))
    yield s.before_the_answer_is_due(part)
    s.acts.accepts(part, again=True)
    yield s.later(minutes=(40, 200))
    s.acts.packs(part)
    yield s.later(minutes=(15, 90))
    s.acts.staff_send(part, s.rider()) if part.method == "partner_courier" else s.acts.sends(part)
    yield s.later(minutes=(30, 120))
    s.acts.types_code(part)
    s.acts.writes_payment(part)


@way("a phone sends the same order again", days=5, group="what meets")
def _same_order_again(s: Stage) -> Story:
    good = s.good("brought")
    buyer, key = s.buyer(good.price, s.homes_for(good)), s.a_key()
    method = s.method_of(good, s.market.homes[buyer.name])
    s.acts.fills_cart(buyer, [(good, 1)])
    total = good.price + s.fee_of(good, buyer, method)

    def press() -> Order:
        return s.acts.order(
            buyer, [(good, 1)], method, cart=False, quoted=total, key=key, book=False
        )

    one, two = s.at_once(press, press)
    three = press()
    assert isinstance(one, Order), one
    assert isinstance(two, Order), two
    assert one.id == two.id == three.id, "one press on a bad line made two orders"
    s.acts.book.placed(one)
    yield from _at_the_door(s, _one(one))
