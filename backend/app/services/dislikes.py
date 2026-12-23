"""What the user said was wrong with the outfits they dismissed, as rules for new suggestions."""

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import combinations
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.learning import ItemPairScore
from app.models.outfit import Outfit, OutfitStatus, RejectReason, UserFeedback

# Taste changes, and a season later the same piece may be welcome again.
REMEMBER_DAYS = 180
# One look that did not suit the occasion says little about each piece in it.
WRONG_FOR_OCCASION_AFTER = 2
WEAK_PAIR_BELOW = -0.2
WEAK_PAIR_AFTER = 2

Pair = frozenset[UUID]


def pairs_of(item_ids: Iterable[UUID]) -> set[Pair]:
    return {frozenset(pair) for pair in combinations(set(item_ids), 2)}


def _was_worn(outfit: Outfit) -> bool:
    return bool(outfit.feedback and outfit.feedback.worn_at)


def is_dismissed(outfit: Outfit) -> bool:
    """Dismissed for good: wearing an outfit after all says more than dismissing it did."""
    return outfit.status == OutfitStatus.rejected and not _was_worn(outfit)


def blamed_items(outfit: Outfit) -> set[UUID]:
    """The pieces whose colours and styles a dismissal speaks against."""
    if outfit.reject_reason is None:
        return {oi.item_id for oi in outfit.items}
    if outfit.reject_reason == RejectReason.piece:
        return set(outfit.reject_item_ids or [])
    return set()


def blamed_pairs(outfit: Outfit) -> set[Pair]:
    """The combinations a dismissal speaks against."""
    if outfit.reject_reason is None:
        return pairs_of(oi.item_id for oi in outfit.items)
    if outfit.reject_reason == RejectReason.clash:
        return pairs_of(outfit.reject_item_ids or [])
    return set()


@dataclass(frozen=True)
class Dislikes:
    # Named by the user.
    pieces: frozenset[UUID] = frozenset()
    pairs: frozenset[Pair] = frozenset()
    # Pieces that keep turning up in looks dismissed as wrong for this occasion.
    wrong_for_occasion: frozenset[UUID] = frozenset()
    # Whole looks dismissed for this occasion.
    looks: frozenset[frozenset[UUID]] = frozenset()
    # Combinations that only do badly overall, without the user having named them.
    weak_pairs: frozenset[Pair] = frozenset()

    @property
    def demoted(self) -> frozenset[UUID]:
        return self.pieces | self.wrong_for_occasion

    def named_in(self, item_ids: Collection[UUID], wanted: Collection[UUID] = ()) -> int:
        """How many known dislikes an outfit repeats, apart from pieces asked for this time."""
        ids = frozenset(item_ids)
        return (
            len((ids & self.demoted) - set(wanted))
            + sum(pair <= ids and not pair <= set(wanted) for pair in self.pairs)
            + (ids in self.looks)
        )

    def weak_in(self, item_ids: Collection[UUID]) -> int:
        return len(pairs_of(item_ids) & self.weak_pairs)


def _answered_at(outfit: Outfit) -> datetime:
    return outfit.responded_at or outfit.created_at


def gather(outfits: Iterable[Outfit], occasion: str | None = None) -> Dislikes:
    """Read the dislikes out of answered outfits, letting a later yes cancel an earlier no."""
    pieces: set[UUID] = set()
    pairs: set[Pair] = set()
    looks: set[frozenset[UUID]] = set()
    unsuited: Counter[UUID] = Counter()

    for outfit in sorted(outfits, key=_answered_at):
        ids = frozenset(oi.item_id for oi in outfit.items)
        if not is_dismissed(outfit):
            pieces -= ids
            pairs -= pairs_of(ids)
            looks.discard(ids)
            if outfit.occasion == occasion:
                for item_id in ids:
                    unsuited.pop(item_id, None)
            continue
        reason = outfit.reject_reason
        if reason == RejectReason.piece:
            pieces |= blamed_items(outfit) & ids
        elif reason == RejectReason.clash:
            pairs |= {pair for pair in blamed_pairs(outfit) if pair <= ids}
        elif reason != RejectReason.not_today and outfit.occasion == occasion:
            looks.add(ids)
            if reason == RejectReason.occasion:
                unsuited.update(ids)

    return Dislikes(
        pieces=frozenset(pieces),
        pairs=frozenset(pairs),
        looks=frozenset(looks),
        wrong_for_occasion=frozenset(
            item_id for item_id, count in unsuited.items() if count >= WRONG_FOR_OCCASION_AFTER
        ),
    )


class DislikeService:
    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def _answered(self) -> list[Outfit]:
        since = datetime.now(UTC) - timedelta(days=REMEMBER_DAYS)
        result = await self.db.scalars(
            select(Outfit)
            .where(
                Outfit.user_id == self.user_id,
                or_(Outfit.responded_at >= since, Outfit.created_at >= since),
                or_(
                    Outfit.status.in_([OutfitStatus.accepted, OutfitStatus.rejected]),
                    Outfit.feedback.has(UserFeedback.worn_at.is_not(None)),
                ),
            )
            .options(selectinload(Outfit.items), selectinload(Outfit.feedback))
        )
        return list(result)

    async def named(self) -> Dislikes:
        return gather(await self._answered())

    async def for_occasion(self, occasion: str) -> Dislikes:
        named = gather(await self._answered(), occasion)
        weak = await self.db.execute(
            select(ItemPairScore.item1_id, ItemPairScore.item2_id).where(
                ItemPairScore.user_id == self.user_id,
                ItemPairScore.compatibility_score < WEAK_PAIR_BELOW,
                ItemPairScore.times_paired >= WEAK_PAIR_AFTER,
            )
        )
        return Dislikes(
            pieces=named.pieces,
            pairs=named.pairs,
            looks=named.looks,
            wrong_for_occasion=named.wrong_for_occasion,
            weak_pairs=frozenset(frozenset(pair) for pair in weak.all()),
        )

    async def forget(self, item_ids: Collection[UUID]) -> bool:
        """Drop a disliked piece (one id) or combination (two). False when there is none."""
        forgotten = frozenset(item_ids)
        reason = RejectReason.piece if len(forgotten) == 1 else RejectReason.clash
        found = False
        for outfit in await self._answered():
            named = set(outfit.reject_item_ids or [])
            if outfit.reject_reason != reason or not forgotten <= named:
                continue
            found = True
            left = named - forgotten
            if reason == RejectReason.piece and left:
                outfit.reject_item_ids = sorted(left)
            else:
                # The dismissal itself stays in the history, but teaches nothing any more.
                outfit.reject_reason = RejectReason.not_today
                outfit.reject_item_ids = None
        await self.db.commit()
        return found
