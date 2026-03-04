'''
4.0.0 IIT-POKERBOTS INCREMENTAL ENGINE (100% ORIGINAL LOGIC MATCH)
'''
from collections import namedtuple, defaultdict
import eval7
import argparse
import os
from queue import Queue
import subprocess
import socket
import sys
from threading import Thread
import time
from datetime import datetime
import traceback
import random
import glob
import itertools
import json

# ==============================================================================
# TOURNAMENT CONFIGURATION
# ==============================================================================
BOTS_DIR = "bots"
RESULTS_FILE = 'tournament_results.json'
WRITE_LOGS = False  # Set to True if you want .glog and .plog files saved
PYTHON_CMD = "python"

# ORIGINAL ENGINE CONSTANTS
GAME_LOG_FOLDER = './logs'
PLAYER_LOG_SIZE_LIMIT = 524288
GAME_CLOCK = 30.0
BUILD_TIMEOUT = 10.0
CONNECT_TIMEOUT = 15.0 # Increased to 15s to prevent Windows cold-start timeouts
NUM_ROUNDS = 1000
STARTING_STACK = 5000
BIG_BLIND = 20
SMALL_BLIND = 10

# Format Utils ---------------------------------------------------------------------------------------
CCARDS = lambda cards: ','.join(map(str, cards))
PCARDS = lambda cards: '[{}]'.format(' '.join(map(str, cards)))
PVALUE = lambda name, value: ', {} ({})'.format(name, value)
STATUS = lambda players: ''.join([PVALUE(p.name, p.bankroll) for p in players])
STREET_LABELS = ['Flop', 'Turn', 'River']

# Actions --------------------------------------------------------------------------------------------
ActionFold = namedtuple('ActionFold', [])
ActionCall = namedtuple('ActionCall', [])
ActionCheck = namedtuple('ActionCheck', [])
ActionRaise = namedtuple('ActionRaise', ['amount'])
ActionBid = namedtuple('ActionBid', ['amount'])

DECODE_ACTION = {
    'F': ActionFold,
    'C': ActionCall,
    'K': ActionCheck,
    'R': ActionRaise,
    'A': ActionBid,
}

# States ---------------------------------------------------------------------------------------------
HandResult = namedtuple('HandResult', ['payoffs', 'bids', 'parent_state'])

class GameState(
            namedtuple(
                '_GameState',
                ['dealer', 'street', 'auction', 'bids', 'wagers', 'chips', 'hands', 'opp_hands', 'deck', 'parent_state']
            )
    ):
    def calculate_result(self):
        score0 = eval7.evaluate(self.deck.peek(5) + self.hands[0])
        score1 = eval7.evaluate(self.deck.peek(5) + self.hands[1])
        if score0 > score1:
            delta = STARTING_STACK - self.chips[1]
        elif score0 < score1:
            delta = self.chips[0] - STARTING_STACK
        else:  
            delta = (self.chips[0] - self.chips[1]) // 2
        return HandResult([delta, -delta], self.auction, self)

    def get_valid_actions(self):
        if self.auction:
            return {ActionBid}

        active_idx = self.dealer % 2
        cost_to_call = self.wagers[1-active_idx] - self.wagers[active_idx]
        
        if cost_to_call == 0:
            cannot_bet = (self.chips[0] == 0 or self.chips[1] == 0)
            return {ActionCheck} if cannot_bet else {ActionCheck, ActionRaise}
        
        cannot_raise = (cost_to_call == self.chips[active_idx] or self.chips[1-active_idx] == 0)
        return {ActionFold, ActionCall} if cannot_raise else {ActionFold, ActionCall, ActionRaise}

    def get_raise_limits(self):
        active_idx = self.dealer % 2
        cost = self.wagers[1-active_idx] - self.wagers[active_idx]
        max_bet = min(self.chips[active_idx], self.chips[1-active_idx] + cost)
        min_bet = min(max_bet, cost + max(cost, BIG_BLIND))
        return (self.wagers[active_idx] + min_bet, self.wagers[active_idx] + max_bet)

    def get_bid_limits(self):
        active_idx = self.dealer % 2
        max_bid = self.chips[active_idx]
        min_bid = 0
        return (min_bid, max_bid)
    
    def next_street(self):
        if self.street == 5:
            return self.calculate_result()
        if self.street == 0:
            return GameState(1, 3, True, self.bids, [0, 0], self.chips, self.hands, self.opp_hands, self.deck, self)
        return GameState(1, self.street+1, False, self.bids, [0, 0], self.chips, self.hands, self.opp_hands, self.deck, self)
    
    def apply_action(self, action):
        active = self.dealer % 2
        
        if isinstance(action, ActionFold):
            delta = self.chips[0] - STARTING_STACK if active == 0 else STARTING_STACK - self.chips[1]
            return HandResult([delta, -delta], self.bids, self)
            
        if isinstance(action, ActionCall):
            if self.dealer == 0:  
                return GameState(1, 0, self.auction, self.bids, [BIG_BLIND] * 2, [STARTING_STACK - BIG_BLIND] * 2, self.hands, self.opp_hands, self.deck, self)
            
            next_wagers = list(self.wagers)
            next_chips = list(self.chips)
            amt_to_call = next_wagers[1-active] - next_wagers[active]
            next_chips[active] -= amt_to_call
            next_wagers[active] += amt_to_call
            
            state = GameState(self.dealer + 1, self.street, self.auction, self.bids, next_wagers, next_chips, self.hands, self.opp_hands, self.deck, self)
            return state.next_street()
            
        if isinstance(action, ActionCheck):
            if (self.street == 0 and self.dealer > 0) or self.dealer > 1:
                return self.next_street()
            return GameState(self.dealer + 1, self.street, self.auction, self.bids, self.wagers, self.chips, self.hands, self.opp_hands, self.deck, self)
        
        if isinstance(action, ActionBid):
            self.bids[active] = action.amount

            if None not in self.bids: 
                if self.bids[0] == self.bids[1]:
                    rv_card_0 = random.choice(self.hands[0])
                    rv_card_1 = random.choice(self.hands[1])
                    self.opp_hands[0].append(rv_card_1)
                    self.opp_hands[1].append(rv_card_0)

                    new_chips = list(self.chips)
                    new_chips[0] -= self.bids[0]
                    new_chips[1] -= self.bids[1]
                    state = GameState(1, self.street, False, self.bids, self.wagers, new_chips, self.hands, self.opp_hands, self.deck, self)

                else:
                    winner = self.bids.index(max(self.bids))
                    revealed_card = random.choice(self.hands[1 - winner])
                    self.opp_hands[winner].append(revealed_card)

                    new_chips = list(self.chips)
                    new_chips[winner] -= self.bids[1 - winner]
                    state = GameState(1, self.street, False, self.bids, self.wagers, new_chips, self.hands, self.opp_hands, self.deck, self)
                return state
            
            else:
                return GameState(self.dealer + 1, self.street, True, self.bids, self.wagers, self.chips, self.hands, self.opp_hands, self.deck, self)

        next_wagers = list(self.wagers)
        next_chips = list(self.chips)
        added = action.amount - next_wagers[active]
        next_chips[active] -= added
        next_wagers[active] += added
        return GameState(self.dealer + 1, self.street, self.auction, self.bids, next_wagers, next_chips, self.hands, self.opp_hands, self.deck, self)

# BotWrapper --------------------------------------------------------------------------------------
class BotProcess:
    def __init__(self, name, file_path):
        self.name = name
        self.file_path = file_path
        self.time_bank = GAME_CLOCK
        self.bankroll = 0
        self.proc = None
        self.socketfile = None
        self.bytes_queue = Queue()
        self.query_times = []
        self.hand_response_times = {}
        self.wins = 0
        self.auction_wins = 0
        self.auction_total = 0
        self.bids = []

    def run(self):
        try:
            server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            with server_socket:
                server_socket.bind(('', 0))
                server_socket.settimeout(CONNECT_TIMEOUT)
                server_socket.listen()
                port = server_socket.getsockname()[1]

                # DYNAMIC PATH INJECTION SO BOTS FIND PKBOT
                env = os.environ.copy()
                env["PYTHONIOENCODING"] = "utf-8"
                current_pythonpath = env.get("PYTHONPATH", "")
                root_dir = os.path.abspath(os.getcwd())
                env["PYTHONPATH"] = f"{root_dir}{os.pathsep}{current_pythonpath}" if current_pythonpath else root_dir

                proc = subprocess.Popen(
                    [PYTHON_CMD, self.file_path, str(port)],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    cwd=os.path.dirname(self.file_path), env=env)
                self.proc = proc
                def enqueue_output(out, queue):
                    try:
                        for line in out:
                            queue.put(line)
                    except ValueError:
                        pass
                Thread(target=enqueue_output, args=(proc.stdout, self.bytes_queue), daemon=True).start()
                client_socket, _ = server_socket.accept()
                with client_socket:
                    client_socket.settimeout(CONNECT_TIMEOUT)
                    sock = client_socket.makefile('rw')
                    self.socketfile = sock
        except (TypeError, ValueError):
            pass
        except OSError as e:
            self.bytes_queue.put(traceback.format_exc().encode())
        except socket.timeout:
            pass

    def stop(self):
        if self.socketfile is not None:
            try:
                self.socketfile.write('Q\n')
                self.socketfile.close()
            except socket.timeout:
                pass
            except OSError:
                pass
        if self.proc is not None:
            try:
                outs, _ = self.proc.communicate(timeout=CONNECT_TIMEOUT)
                self.bytes_queue.put(outs)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                outs, _ = self.proc.communicate()
                self.bytes_queue.put(outs)
        
        # LOG WRITING TOGGLE
        if WRITE_LOGS:
            os.makedirs(GAME_LOG_FOLDER, exist_ok=True)
            with open(os.path.join(GAME_LOG_FOLDER, self.name + '.plog'), 'wb') as log_file:
                bytes_written = 0
                for output in self.bytes_queue.queue:
                    try:
                        bytes_written += log_file.write(output)
                        if bytes_written >= PLAYER_LOG_SIZE_LIMIT:
                            break
                    except TypeError:
                        pass

    def query(self, state, player_message, game_log, round_num):
        valid_actions = state.get_valid_actions() if isinstance(state, GameState) else {ActionCheck}
        if self.socketfile is not None and self.time_bank > 0.:
            clause = ''
            try:
                player_message[0] = 'T{:.3f}'.format(self.time_bank)
                message = ' '.join(player_message) + '\n'
                del player_message[1:]  
                start_time = time.perf_counter()
                self.socketfile.write(message)
                self.socketfile.flush()
                clause = self.socketfile.readline().strip()
                end_time = time.perf_counter()
                response_time = end_time - start_time
                self.time_bank -= response_time
                self.query_times.append(response_time)
                self.hand_response_times[round_num] = self.hand_response_times.get(round_num, 0) + response_time
                if self.time_bank <= 0.:
                    raise socket.timeout
                action = DECODE_ACTION[clause[0]]
                if action in valid_actions:
                    if clause[0] == 'R':
                        if '.' in clause[1:]:
                            game_log.append(self.name + ' attempted illegal ActionRaise({}) with decimal'.format(clause[1:]))
                            self.bytes_queue.put(f"[Round#{round_num}] Tried to raise with decimal amount: {clause[1:]}\n".encode())
                            return ActionCheck() if ActionCheck in valid_actions else ActionFold()
                        amount = int(clause[1:])
                        min_raise, max_raise = state.get_raise_limits()
                        if min_raise <= amount <= max_raise:
                            return action(amount)
                    elif clause[0] == 'A':
                        if '.' in clause[1:]:
                            game_log.append(self.name + ' attempted illegal bid with decimal')
                            self.bytes_queue.put(f"[Round#{round_num}] Tried to bid with decimal amount: {clause[1:]}\n".encode())
                            return ActionCheck() if ActionCheck in valid_actions else ActionFold()
                        amount = int(clause[1:])
                        min_bid, max_bid = state.get_bid_limits()
                        if min_bid <= amount <= max_bid:
                            return action(amount)
                    else:
                        return action()
                
                if clause[0] in ('R', 'A'):
                    game_log.append(self.name + ' attempted illegal ' + action.__name__ + ' with amount ' + str(int(clause[1:])))
                else:
                    game_log.append(self.name + ' attempted illegal ' + action.__name__)

            except socket.timeout:
                error_message = self.name + ' ran out of time'
                game_log.append(error_message)
                self.time_bank = 0.
            except OSError:
                error_message = self.name + ' disconnected'
                game_log.append(error_message)
                self.time_bank = 0.
            except (IndexError, KeyError, ValueError) as e:
                game_log.append(self.name + ' response misformatted: ' + str(clause))
        
        if ActionBid in valid_actions: 
            return ActionBid(0)
        
        return ActionCheck() if ActionCheck in valid_actions else ActionFold()

# PokerMatch -------------------------------------------------------------------------------------------------
class PokerMatch():
    def __init__(self, p1_name, p2_name, small_log=True):
        self.p1_name = p1_name
        self.p2_name = p2_name
        self.small_log = small_log
        self.timestamp = datetime.now()
        self.log = [self.timestamp.strftime('%Y-%m-%d %H:%M:%S ') + self.p1_name + ' vs ' + self.p2_name]
        self.player_messages = [[], []]

    def log_state(self, players, state: GameState):
        if state.street == 3 and state.auction is False and state.dealer == 1:
            for i in range(2):
                if len(state.opp_hands[i]) == 1:
                    self.log.append('{} won the auction and was revealed {}'.format(players[i].name, PCARDS(state.opp_hands[i])))
            
            self.player_messages[0].append('P0')
            self.player_messages[0].append('N' + ','.join([str(x) for x in state.chips]) + '_' + ','.join([str(x) for x in state.bids]) + '_' + CCARDS(state.opp_hands[0]))
            self.player_messages[1].append('P1')
            self.player_messages[1].append('N' + ','.join([str(x) for x in state.chips]) + '_' + ','.join([str(x) for x in state.bids]) + '_' + CCARDS(state.opp_hands[1]))

        if state.street == 0 and state.dealer == 0:
            if not self.small_log:
                self.log.append('{} posts blind: {}'.format(players[0].name, SMALL_BLIND))
                self.log.append('{} posts blind: {}'.format(players[1].name, BIG_BLIND))
                self.log.append('{} received {}'.format(players[0].name, PCARDS(state.hands[0])))
                self.log.append('{} received {}'.format(players[1].name, PCARDS(state.hands[1])))
            else:
                self.log.append('{}: {}'.format(players[0].name, PCARDS(state.hands[0])))
                self.log.append('{}: {}'.format(players[1].name, PCARDS(state.hands[1])))
            self.player_messages[0] = ['T0.', 'P0', 'H' + CCARDS(state.hands[0])]
            self.player_messages[1] = ['T0.', 'P1', 'H' + CCARDS(state.hands[1])]
        elif state.street > 0 and state.dealer == 1:
            board = state.deck.peek(state.street)
            self.log.append(STREET_LABELS[state.street - 3] + ' ' + PCARDS(board) +
                            PVALUE(players[0].name, STARTING_STACK-state.chips[0]) +
                            PVALUE(players[1].name, STARTING_STACK-state.chips[1]))
            compressed_board = 'B' + CCARDS(board)
            self.player_messages[0].append(compressed_board)
            self.player_messages[1].append(compressed_board)

    def log_action(self, name, action, bet_override):
        if isinstance(action, ActionFold):
            phrasing = ' folds'
            code = 'F'
        elif isinstance(action, ActionCall):
            phrasing = ' calls'
            code = 'C'
        elif isinstance(action, ActionCheck):
            phrasing = ' checks'
            code = 'K'
        elif isinstance(action, ActionBid):
            phrasing = ' bids ' + str(action.amount)
            code = 'A' + str(action.amount)
        else:  
            phrasing = (' bets ' if bet_override else ' raises to ') + str(action.amount)
            code = 'R' + str(action.amount)
        if self.small_log:
            self.log.append(name + ' ' + code)
        else:
            self.log.append(name + phrasing)
        self.player_messages[0].append(code)
        self.player_messages[1].append(code)

    def log_result(self, players, result):
        prev = result.parent_state
        if prev.wagers[0] == prev.wagers[1]:
            self.log.append('{} shows {}'.format(players[0].name, PCARDS(prev.hands[0])))
            self.log.append('{} shows {}'.format(players[1].name, PCARDS(prev.hands[1])))
            self.player_messages[0].append('O' + CCARDS(prev.hands[1]))
            self.player_messages[1].append('O' + CCARDS(prev.hands[0]))
        if self.small_log:
            self.log.append('{}: {:+d}'.format(players[0].name, result.payoffs[0]))
            self.log.append('{}: {:+d}'.format(players[1].name, result.payoffs[1]))
        else:
            self.log.append('{} awarded {}'.format(players[0].name, result.payoffs[0]))
            self.log.append('{} awarded {}'.format(players[1].name, result.payoffs[1]))
        self.player_messages[0].append('D' + str(result.payoffs[0]))
        self.player_messages[1].append('D' + str(result.payoffs[1]))

    def play_hand(self, players, round_num):
        deck = eval7.Deck()
        deck.shuffle()
        hands = [deck.deal(2), deck.deal(2)]
        wagers = [SMALL_BLIND, BIG_BLIND]
        chips = [STARTING_STACK - SMALL_BLIND, STARTING_STACK - BIG_BLIND]
        state = GameState(0, 0, False, [None, None], wagers, chips, hands, [[], []], deck, None)
        
        while not isinstance(state, HandResult):
            self.log_state(players, state)
            active = state.dealer % 2
            player = players[active]
            action = player.query(state, self.player_messages[active], self.log, round_num)
            bet_override = (state.wagers == [0, 0])
            self.log_action(player.name, action, bet_override)
            previous_auction = state.auction
            state = state.apply_action(action)
            if previous_auction and not isinstance(state, HandResult) and not state.auction:
                players[0].auction_total += 1
                players[1].auction_total += 1
                players[0].bids.append(state.bids[0])
                players[1].bids.append(state.bids[1])
                if state.bids[0] > state.bids[1]:
                    players[0].auction_wins += 1
                elif state.bids[1] > state.bids[0]:
                    players[1].auction_wins += 1
            
        self.log_result(players, state)
        for player, player_message, delta in zip(players, self.player_messages, state.payoffs):
            player.query(state, player_message, self.log, round_num)
            player.bankroll += delta
            if delta > 0:
                player.wins += 1

    def run(self, b1_file, b2_file):
        players = [
            BotProcess(self.p1_name, b1_file),
            BotProcess(self.p2_name, b2_file)
        ]
        all_bots = list(players)
        for player in players:
            player.run()
        for round_num in range(1, NUM_ROUNDS + 1):
            self.log.append('')
            self.log.append('Round #' + str(round_num) + STATUS(players))
            self.play_hand(players, round_num)
            players = players[::-1]
        self.log.append('')
        self.log.append('Final' + STATUS(players))

        for player in players:
            player.stop()

        if WRITE_LOGS:
            name = f"{self.timestamp.strftime('%Y%m%d-%H%M%S-%f')}.glog"
            os.makedirs(GAME_LOG_FOLDER, exist_ok=True)
            with open(os.path.join(GAME_LOG_FOLDER, name), 'w') as log_file:
                log_file.write('\n'.join(self.log))
                
        # Return bankrolls to the tournament wrapper
        return all_bots[0].bankroll, all_bots[1].bankroll

# ==============================================================================
# TOURNAMENT RUNNER (INCREMENTAL & SEQUENTIAL)
# ==============================================================================
def load_results():
    if os.path.exists(RESULTS_FILE):
        try:
            with open(RESULTS_FILE, 'r') as f:
                return json.load(f)
        except json.JSONDecodeError:
            pass
    return {}

def save_results(matrix):
    with open(RESULTS_FILE, 'w') as f:
        json.dump(matrix, f, indent=4)

def run_tournament():
    print("="*60)
    print("🚀 INITIALIZING EXACT ENGINE REPLICA TOURNAMENT")
    print("="*60)
    
    bot_paths = glob.glob(os.path.join(BOTS_DIR, "*.py"))
    all_bots = [(os.path.basename(f).replace('.py', ''), os.path.abspath(f)) 
                for f in bot_paths if os.path.basename(f) not in {"run_tournament.py", "engine.py", "config.py", "__init__.py"}]
    
    if not all_bots:
        print(f"❌ No bot files found in the '{BOTS_DIR}' directory.")
        return

    matchups = list(itertools.combinations(all_bots, 2))
    matrix = load_results()
    leaderboard = defaultdict(int)
    valid_bot_names = [b[0] for b in all_bots]
    
    print(f"Found {len(all_bots)} bots. Total possible head-to-head matches: {len(matchups)}\n")
    
    for i, ((b1_name, b1_file), (b2_name, b2_file)) in enumerate(matchups, 1):
        
        if b1_name not in matrix: matrix[b1_name] = {}
        if b2_name not in matrix: matrix[b2_name] = {}

        if b2_name in matrix[b1_name]:
            s1 = matrix[b1_name][b2_name]
            s2 = matrix[b2_name][b1_name]
            print(f"Match {i}/{len(matchups)}: {b1_name} vs {b2_name} -> ⏭️  SKIPPED (Cached: {s1} to {s2})")
            leaderboard[b1_name] += s1
            leaderboard[b2_name] += s2
            continue
            
        print(f"Match {i}/{len(matchups)}: {b1_name} vs {b2_name} ", end="", flush=True)
        
        match = PokerMatch(b1_name, b2_name, small_log=True)
        s1, s2 = match.run(b1_file, b2_file)
        
        print(f"-> ✅ DONE | {b1_name}: {s1} | {b2_name}: {s2}")
        
        matrix[b1_name][b2_name] = s1
        matrix[b2_name][b1_name] = s2
        leaderboard[b1_name] += s1
        leaderboard[b2_name] += s2
        
        save_results(matrix)

    print("\n" + "="*40)
    print("🏆 TOURNAMENT LEADERBOARD 🏆")
    print("="*40)
    sorted_leaderboard = sorted(leaderboard.items(), key=lambda x: x[1], reverse=True)
    for rank, (bot, total_score) in enumerate(sorted_leaderboard, 1):
        print(f"{rank}. {bot:<15} : {total_score:>8} chips")

    print("\n" + "="*60)
    print("⚔️  HEAD-TO-HEAD MATRIX (Row's profit vs Column)")
    print("="*60)
    header = f"{'':>10} | " + " | ".join([f"{b:>10}" for b in valid_bot_names])
    print(header)
    print("-" * len(header))
    for row_bot in valid_bot_names:
        row_str = f"{row_bot:>10} | "
        for col_bot in valid_bot_names:
            if row_bot == col_bot: row_str += f"{'-':>10} | "
            else: row_str += f"{matrix.get(row_bot, {}).get(col_bot, 0):>10} | "
        print(row_str)

if __name__ == "__main__":
    run_tournament()