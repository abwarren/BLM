from enum import Enum

class State(str, Enum):
    CANDIDATE = 'CANDIDATE'
    CONFIRMED = 'CONFIRMED'
    ENTERED = 'ENTERED'
    EXPIRED = 'EXPIRED'
    REJECTED = 'REJECTED'
    CANCELLED = 'CANCELLED'

TERMINAL = {State.ENTERED, State.EXPIRED, State.REJECTED, State.CANCELLED}

ALLOWED = {
    State.CANDIDATE: {State.CONFIRMED, State.EXPIRED, State.REJECTED, State.CANCELLED},
    State.CONFIRMED: {State.ENTERED, State.EXPIRED, State.REJECTED, State.CANCELLED},
    State.ENTERED: set(),
    State.EXPIRED: set(),
    State.REJECTED: set(),
    State.CANCELLED: set(),
}
