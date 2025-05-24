"""Pattern matching for speaker identification."""

from .speaker_matcher import HansardPatternMatcher, ImprovedHansardPatternMatcher
from .patterns import SpeakerPatterns, SpeakerTemplate
from .validators import ContextValidators

__all__ = [
    'HansardPatternMatcher',
    'ImprovedHansardPatternMatcher',
    'SpeakerPatterns',
    'SpeakerTemplate',
    'ContextValidators'
]
