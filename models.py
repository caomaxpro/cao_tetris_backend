import json


class Player:
    def __init__(self, ws, player_id, name=None):
        self.ws = ws
        self.player_id = player_id
        self.name = name

    def __repr__(self):
        return f"Player(id={self.player_id}, name={self.name})"

    def to_dict(self):
        return {
            "player_id": self.player_id,
            "name": self.name
        }

    def to_json(self):
        return json.dumps(self.to_dict())

class Ticket:
    def __init__(self, type, payload):
        self.type = type
        self.payload = payload

    def to_dict(self):
        return {"type": self.type, "payload": self.payload}

    def to_json(self):
        return json.dumps(self.to_dict())

    def __str__(self):
        return self.to_json()
