import random

def generate_piece_queue(init: bool, is_test: bool = False):
    tetromino_types = ['I', 'O', 'T', 'S', 'Z', 'J', 'L']
    bag1 = tetromino_types[:]
    if is_test:
        # Đảm bảo 'T' luôn ở đầu bag1
        bag1.remove('T')
        random.shuffle(bag1)
        bag1 = ['T'] + bag1
    else:
        random.shuffle(bag1)
    if init:
        bag2 = tetromino_types[:]
        random.shuffle(bag2)
        queue = bag1 + bag2  # 14 viên cho mở đầu game
    else:
        queue = bag1  # 7 viên cho các lần tiếp theo
    return queue