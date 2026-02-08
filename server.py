import asyncio
import time
import websockets
import json

from helper import generate_piece_queue
from models import Ticket, Player


rooms = {}  # room_id: list of Player
lobbies = {}  # mode: list of Player
pending_rooms = {}  # room_id: {'players': [Player, ...], 'accepted': {id: bool}}
garbage_queues = {}


async def handle_leave(websocket, data):
    room_id = data.get("room_id")
    if room_id and room_id in rooms:
        player = next((p for p in rooms[room_id] if p.ws == websocket), None)
        if player:
            rooms[room_id].remove(player)
            ticket = Ticket(
                type="leave",
                payload={"info": f"Left room {room_id}", "room_id": room_id}
            )
            await websocket.send(ticket.to_json())

async def handle_broadcast(websocket, data):
    room_id = data.get("room_id")
    msg = data.get("msg")
    if room_id and room_id in rooms:
        sender = next((p for p in rooms[room_id] if p.ws == websocket), None)
        for player in rooms[room_id]:
            if player.ws != websocket:
                ticket = Ticket(
                    type="broadcast",
                    payload={"msg": msg, "from": sender.player_id if sender else None, "room_id": room_id}
                )
                await player.ws.send(ticket.to_json())

async def handle_control_game(websocket, data):
    payload = data.get("payload") or {}
    room_id = payload.get("room_id")
    sender_id = payload.get("player_id")
    opponent_id = payload.get("opponent_id")
    action = payload.get("action")
    g_lines = payload.get("g_lines")
    piece_queue = payload.get("piece_queue", None)
    playfield = payload.get("playfield", None)
    init = payload.get("init", False)

    if room_id not in rooms:
        return

    sender = next((p for p in rooms[room_id] if p.player_id == sender_id), None)
    opponent = next((p for p in rooms[room_id] if p.player_id == opponent_id), None)
    # Nếu không tìm thấy opponent, fallback sang player còn lại
    if not opponent:
        opponent = next((p for p in rooms[room_id] if p.ws != websocket), None)
        
    if action == "gameover":
        await handle_gameover(websocket, data)
        return

    if action == "send_garbage":
        if room_id not in garbage_queues:
            garbage_queues[room_id] = []
        garbage_queues[room_id].append({
            "player_id": sender_id,
            "g_lines": g_lines,
            "timestamp": time.time()
        })
        return

    elif action == "update_mini_playfield":
        ticket = Ticket(
            type="control_game",
            payload={
                "action": "update_mini_playfield",
                "from": sender_id,
                "playfield": playfield,
                "room_id": room_id
            }
        )
        if opponent:
            await opponent.ws.send(ticket.to_json())
            
        return

    elif action == "generate_piece_queue":
        piece_queue = generate_piece_queue(init=False)
        queue_str = ','.join(piece_queue)
        ticket = Ticket(
            type="control_game",
            payload={
                "action": "update_piece_queue",
                "piece_queue": queue_str,
                "room_id": room_id
            }
        )
        for player in rooms[room_id]:
            await player.ws.send(ticket.to_json())
            
        return

    elif action == "update_queue":
        ticket = Ticket(
            type="control_game",
            payload={
                "action": "update_piece_queue",
                "from": sender_id,
                "piece_queue": piece_queue,
                "room_id": room_id
            }
        )
        if opponent:
            await opponent.ws.send(ticket.to_json())
            
        return 
    else:
        pass

async def garbage_tick_loop():
    while True:
        await asyncio.sleep(0.1) 
        
        for room_id, queue in list(garbage_queues.items()):
            if not queue or room_id not in rooms:
                continue
            
            garbage_by_player = {}
            
            for item in queue:
                pid = item["player_id"]
                garbage_by_player[pid] = garbage_by_player.get(pid, 0) + item["g_lines"]

            pids = list(garbage_by_player.keys())
            
            if len(pids) == 2:
                g1, g2 = garbage_by_player[pids[0]], garbage_by_player[pids[1]]
                send_to_1 = max(0, g2 - g1)
                send_to_2 = max(0, g1 - g2)
                
            elif len(pids) == 1:
                g1 = garbage_by_player[pids[0]]
                send_to_1 = 0
                send_to_2 = g1
                
            else:
                send_to_1 = send_to_2 = 0
                
            # print(rooms.get(room_id, []))

            for player in rooms.get(room_id, []):
                if len(pids) == 2:
                    if player.player_id == pids[0] and send_to_1 > 0:
                        ticket = Ticket(
                            type="control_game",
                            payload={
                                "action": "receive_garbage",
                                "from": pids[1],
                                "g_lines": send_to_1,
                                "room_id": room_id
                            }
                        )
                        await player.ws.send(ticket.to_json())
                        
                    elif player.player_id == pids[1] and send_to_2 > 0:
                        ticket = Ticket(
                            type="control_game",
                            payload={
                                "action": "receive_garbage",
                                "from": pids[0],
                                "g_lines": send_to_2,
                                "room_id": room_id
                            }
                        )
                        await player.ws.send(ticket.to_json())
                        
                elif len(pids) == 1:
                    if player.player_id != pids[0] and send_to_2 > 0:
                        ticket = Ticket(
                            type="control_game",
                            payload={
                                "action": "receive_garbage",
                                "from": pids[0],
                                "g_lines": send_to_2,
                                "room_id": room_id
                            }
                        )
                        await player.ws.send(ticket.to_json())
                        
            garbage_queues[room_id] = []

async def handle_surrender(websocket, data):
    room_id = data.get("room_id")
    player_id = data.get("player_id")
    if not room_id:
        return

    if room_id in rooms:
        for player in rooms[room_id]:
            if player.ws != websocket:
                ticket = Ticket(
                    type="info",
                    payload={
                        "info": f"Player {player_id} has surrendered. Room {room_id} will be closed.",
                        "room_id": room_id
                    }
                )
                await player.ws.send(ticket.to_json())
        del rooms[room_id]

    if room_id in garbage_queues:
        del garbage_queues[room_id]

async def handle_find_game(websocket, data):
    payload = data.get("payload")
    if not payload:
        return

    mode = payload.get("mode")
    player_id = payload.get("player_id")
    player_name = payload.get("player_name")
    if not mode or not player_id or not player_name:
        return

    if mode not in lobbies:
        lobbies[mode] = []
    lobbies[mode].append(Player(websocket, player_id, player_name))

    ticket = Ticket(
        type="info",
        payload={"info": f"Waiting for opponent in {mode} mode..."}
    )
    await websocket.send(ticket.to_json())

    if len(lobbies[mode]) < 2:
        return

    p1 = lobbies[mode].pop(0)
    p2 = lobbies[mode].pop(0)
    room_id = f"{mode}_{p1.player_id}_{p2.player_id}"
    pending_rooms[room_id] = {
        'players': [p1, p2],
        'accepted': {p1.player_id: False, p2.player_id: False}
    }
    for player in [p1, p2]:
        payload = {
            "room_id": room_id,
            "players": [
                {"name": p1.name, "id": p1.player_id},
                {"name": p2.name, "id": p2.player_id}
            ],
        }
        ticket = Ticket(type="request_accept_match", payload=payload)
        await player.ws.send(ticket.to_json())

async def handle_accept_room(websocket, data):
    payload = data.get("payload")
    room_id = payload.get("room_id")
    player_id = payload.get("player_id")
    accept = payload.get("accept")
    print(f"[handle_accept_room] room_id: {room_id}, player_id: {player_id}, accept: {accept}")

    if not room_id or not player_id or accept is None:
        print("[handle_accept_room] Missing required data, returning early.")
        return

    if room_id not in pending_rooms or player_id not in pending_rooms[room_id]['accepted']:
        print("[handle_accept_room] Room or player not found in pending_rooms, returning early.")
        return

    pending_rooms[room_id]['accepted'][player_id] = accept
    print(f"[handle_accept_room] Updated accepted: {pending_rooms[room_id]['accepted']}")

    if not all(pending_rooms[room_id]['accepted'].values()):
        if not accept:
            print("[handle_accept_room] Match declined, sending decline_request to all players.")
            for player in pending_rooms[room_id]['players']:
                ticket = Ticket(
                    type="decline_request",
                    payload={
                        "info": "Match declined. Returning to lobby.",
                        "room_id": room_id,
                        "request_accept": False
                    }
                )
                print(f"[handle_accept_room] Sending decline_request to player {player.player_id}")
                await player.ws.send(ticket.to_json())
            del pending_rooms[room_id]
        return

    # Both accepted
    players = pending_rooms[room_id]['players']
    print(f"[handle_accept_room] Both accepted, players: {players}")
    rooms[room_id] = players.copy()

    piece_queue = generate_piece_queue(init=True, is_test=True)
    queue_str = ','.join(piece_queue)

    for player in players:
        opponent_info = next(({"name": p.name, "id": p.player_id} for p in players if p.player_id != player.player_id), None)
        print(f"[handle_accept_room] Sending accept_request to player {player.player_id}, opponent: {opponent_info}")
        ticket = Ticket(
            type="accept_request",
            payload={
                "info": f"Room {room_id} created!",
                "room_id": room_id,
                "opponent": opponent_info,
                "mode": room_id.split('_')[0],
                "piece_queue": queue_str
            }
        )
        await player.ws.send(ticket.to_json())

    del pending_rooms[room_id]
    print(f"[handle_accept_room] Room {room_id} created and pending_rooms cleaned up.")
    
# ...existing code...

async def handle_gameover(websocket, data):
    payload = data.get("payload") or {}
    room_id = payload.get("room_id")
    player_id = payload.get("player_id")
    result = payload.get("result")  # optional from frontend
    reason = payload.get("reason")  # optional from frontend

    print(f"[handle_gameover] payload={payload}")

    if not room_id or room_id not in rooms:
        print(f"[handle_gameover] invalid room_id: {room_id}")
        return

    players = rooms.get(room_id, [])
    loser = next((p for p in players if p.player_id == player_id), None)
    winner = next((p for p in players if p.player_id != player_id), None)

    print(f"[handle_gameover] room_id={room_id}, loser={loser}, winner={winner}")

    if loser:
        ticket = Ticket(
            type="control_game",
            payload={
                "action": "gameover",
                "result": "lose",
                "info": "You lost the game.",
                "room_id": room_id,
                "player_id": loser.player_id,
                "reason": reason,
            }
        )
        await loser.ws.send(ticket.to_json())
        print(f"[handle_gameover] sent lose to {loser.player_id}")

    if winner:
        ticket = Ticket(
            type="control_game",
            payload={
                "action": "gameover",
                "result": "win",
                "info": "You won the game!",
                "room_id": room_id,
                "player_id": winner.player_id,
                "reason": reason,
            }
        )
        await winner.ws.send(ticket.to_json())
        print(f"[handle_gameover] sent win to {winner.player_id}")

    # cleanup
    if room_id in rooms:
        del rooms[room_id]
        print(f"[handle_gameover] removed room {room_id}")
    if room_id in garbage_queues:
        del garbage_queues[room_id]
        print(f"[handle_gameover] removed garbage queue for {room_id}")

# ...existing code...

async def handle_error(websocket, message):
    ticket = Ticket(
        type="error",
        payload={"error": message}
    )
    await websocket.send(ticket.to_json())

async def handler(websocket):
    try:
        async for message in websocket:
            data = json.loads(message)
            action = data.get("type")
            
            print(f"[GAME ACTION]: {action}")
            
            if action == "find_game":
                await handle_find_game(websocket, data)
            elif action == "accept_request":
                await handle_accept_room(websocket, data)
            elif action == "control_game":
                await handle_control_game(websocket, data)
            elif action == "gameover":
                await handle_gameover(websocket, data)
            elif action == "surrender":
                await handle_surrender(websocket, data)
            elif action == "leave":
                await handle_leave(websocket, data)
            elif action == "broadcast":
                await handle_broadcast(websocket, data)
            else:
                await handle_error(websocket, "Unknown Error!!!")
    except websockets.ConnectionClosedError as e:
        pass
    except Exception as e:
        pass
    finally:
        # Clean up: remove from lobbies, rooms, pending_rooms
        for mode in lobbies:
            lobbies[mode] = [p for p in lobbies[mode] if p.ws != websocket]
        for room in rooms.values():
            room[:] = [p for p in room if p.ws != websocket]
        for room_id in list(pending_rooms):
            pending_rooms[room_id]['players'] = [p for p in pending_rooms[room_id]['players'] if p.ws != websocket]
            if not pending_rooms[room_id]['players']:
                del pending_rooms[room_id]

async def main():
    print("Server running...")
    asyncio.create_task(garbage_tick_loop())
    async with websockets.serve(handler, "0.0.0.0", 3000, ping_timeout=60):
        await asyncio.Future()  # run forever

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Server stopped by user (Ctrl+C).")
        
        
# watchmedo auto-restart --patterns="*.py" --recursive -- python server.py