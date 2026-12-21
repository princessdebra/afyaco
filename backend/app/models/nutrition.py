from sqlalchemy import Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin


class NutritionFood(IdMixin, TimestampMixin, Base):
    """Verified per-100g nutrition values, keyed by a normalised food search
    term. Rows are filled lazily from USDA FoodData Central the first time a
    food is seen; `source` records where each row came from so rows from other
    verified tables (e.g. the Kenya Food Composition Tables) can sit alongside.
    Not tenant-scoped: food composition is the same for every insurer.
    """

    __tablename__ = "nutrition_foods"

    search_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    description: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(64))
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kcal_100g: Mapped[float] = mapped_column(Float)
    protein_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    carbs_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    fat_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
