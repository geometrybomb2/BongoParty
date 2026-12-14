"""Regression: activity markers must not crash the shared Live2D renderer."""
from render import RenderPet

pet = RenderPet.__new__(RenderPet)
pet.command(["activity"], 1.0)
pet.command([], 1.0)
pet.command(["effects", 1], 1.0)
print("PASS: Live2D renderer ignores activity markers")
