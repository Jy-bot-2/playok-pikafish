"""Export tracked Xiangqi games as Dpxq/DhtmlXQ, text, or JSON.

DhtmlXQ coordinate and tag specification:
https://www.dpxq.com/hldcg/dhtmlxq/dhtmlxq_show.htm
"""

from datetime import datetime
import json
import re

from board import START, apply_move

START_FEN = 'rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1'
# Piece order: Red's rook through pawns, then Black's rook through pawns.
# Coordinates use the top-left as (0,0) and bottom-right as (8,9).
START_BINIT = '8979695949392919097717866646260600102030405060708012720323436383'
MOVE = re.compile(r'[a-i][0-9][a-i][0-9]\Z')
RECORD_NOTE = 'Only moves verified by the tracker are included; this is not a server game-history download.'


def dhtml_move(move):
    if not isinstance(move, str) or MOVE.fullmatch(move) is None:
        raise ValueError(f'Invalid ICCS move: {move!r}')
    return ''.join(f'{ord(move[offset])-ord("a")}{9-int(move[offset+1])}' for offset in (0, 2))


def build_record(moves, scores=None, *, playing_side='black', result_text=None,
                 started_at=None, game_finished=False):
    moves = list(moves)
    position = START
    for index, move in enumerate(moves):
        dhtml_move(move)
        position = apply_move(position, move, 'red' if index % 2 == 0 else 'black')
    evaluations = []
    for ply, score in sorted((scores or {}).items()):
        if 0 <= ply <= len(moves):
            evaluations.append(dict(ply=ply, kind=score['kind'], value=score['value'],
                                    depth=score['depth'], perspective='red'))
    return dict(format='playok-pikafish-record', version=1,
                started_at=started_at or datetime.now().astimezone().isoformat(timespec='seconds'),
                title='PlayOK Xiangqi game', playing_side=playing_side,
                game_finished=game_finished, result_text=result_text,
                # Player numbers alone do not establish a winner's color.
                result='draw' if result_text and result_text.strip().lower() == 'draw' else 'unknown',
                initial_fen=START_FEN, moves=moves, move_count=len(moves),
                evaluations=evaluations, note=RECORD_NOTE)


def _tag(name, value):
    value = str(value).replace('[', '［').replace(']', '］').replace('\r', '').replace('\n', '||')
    return f'[DhtmlXQ_{name}]{value}[/DhtmlXQ_{name}]'


def score_text(score):
    value = score['value']
    display = f'{value / 100:+.2f}' if score['kind'] == 'cp' else f'mate {value:+d}'
    return f'Engine evaluation (Red perspective): {display}; depth {score["depth"]}'


def to_dhtmlxq(record):
    lines = ['[DhtmlXQ]', _tag('ver', 'www_dpxq_com'), _tag('init', '500,350'),
             _tag('title', record['title']), _tag('date', record['started_at'].split('T')[0]),
             _tag('place', 'PlayOK'), _tag('type', '全局'),
             _tag('result', '和棋' if record['result'] == 'draw' else '未知'),
             _tag('binit', START_BINIT),
             _tag('movelist', ''.join(dhtml_move(move) for move in record['moves']))]
    notes = {0: f'Exported by Pikafish for PlayOK. {record["note"]}\nRecorded moves: {record["move_count"]}'}
    if record['result_text']:
        notes[0] += f'\nPlayOK result: {record["result_text"]}'
        lines.append(_tag('endtype', record['result_text']))
    for score in record['evaluations']:
        ply = score['ply']
        notes[ply] = (notes[ply] + '\n' if ply in notes else '') + score_text(score)
    lines.extend(_tag(f'comment{ply}', text) for ply, text in sorted(notes.items()))
    return '\n'.join([*lines, '[/DhtmlXQ]', ''])


def to_text(record):
    lines = [record['title'], f'Recorded at: {record["started_at"]}',
             f'Engine seat: {record["playing_side"].title()}',
             f'Game finished: {"yes" if record["game_finished"] else "no"}',
             f'PlayOK result: {record["result_text"] or "not recorded"}',
             f'Moves: {record["move_count"]}', record['note'], '',
             'Round  Red (ICCS)  Black (ICCS)']
    for index in range(0, len(record['moves']), 2):
        red = record['moves'][index]
        black = record['moves'][index+1] if index+1 < len(record['moves']) else ''
        lines.append(f'{index//2+1:5d}  {red:10s}  {black}')
    if record['evaluations']:
        lines.extend(['', 'Saved evaluations:'])
        lines.extend(f'Ply {score["ply"]}: {score_text(score)}' for score in record['evaluations'])
    return '\n'.join(lines) + '\n'


def serialize_record(record, format_name):
    if format_name == 'dhtmlxq':
        return to_dhtmlxq(record)
    if format_name == 'text':
        return to_text(record)
    if format_name == 'json':
        return json.dumps(record, ensure_ascii=False, indent=2) + '\n'
    raise ValueError(f'Unknown record format: {format_name}')
