"""Auto-register all 5 orthogonal AutoMotion v10 VisualBlocks (zero top-level numpy/PIL imports)."""
from backend.services.studio.automotion.v10.blocks.clean_face_cut import CleanFaceCutBlock
from backend.services.studio.automotion.v10.blocks.data_motion import DataMotionBlock
from backend.services.studio.automotion.v10.blocks.doc_highlight import DocHighlightBlock
from backend.services.studio.automotion.v10.blocks.dynamic_broll import DynamicBRollBlock
from backend.services.studio.automotion.v10.blocks.inframe_card import InFrameCardBlock

__all__ = [
    "CleanFaceCutBlock",
    "DataMotionBlock",
    "DocHighlightBlock",
    "DynamicBRollBlock",
    "InFrameCardBlock",
]
