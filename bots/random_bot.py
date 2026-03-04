from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import random


class Player(BaseBot):

    def __init__(self) -> None:
        pass

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def get_move(self, game_info: GameInfo, current_state: PokerState):

        if current_state.street == 'auction':
            bid = random.randint(0, int(0.3 * current_state.my_chips))
            return ActionBid(bid)

        actions = []

        if current_state.can_act(ActionFold):
            actions.append("fold")

        if current_state.can_act(ActionCall):
            actions.append("call")

        if current_state.can_act(ActionCheck):
            actions.append("check")

        if current_state.can_act(ActionRaise):
            actions.append("raise")

        choice = random.choice(actions)

        if choice == "fold":
            return ActionFold()

        if choice == "call":
            return ActionCall()

        if choice == "check":
            return ActionCheck()

        if choice == "raise":
            min_raise, max_raise = current_state.raise_bounds
            amount = random.randint(min_raise, max_raise)
            return ActionRaise(amount)


if __name__ == '__main__':
    run_bot(Player(), parse_args())