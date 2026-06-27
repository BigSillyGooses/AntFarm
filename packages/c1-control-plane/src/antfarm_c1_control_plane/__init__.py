"""Phase 1 assembly layer — the integrator that composes C1.1/C1.2/C1.3 into the
ControlPlane and runs the ★ kill-gate (populated in WU-1.4).

This is the ONLY Phase-1 package permitted to import the compartments; the
compartments themselves depend only on antfarm_core.
"""

__version__ = "0.0.0"
