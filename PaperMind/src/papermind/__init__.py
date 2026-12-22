"""PaperMind Suite - AI-powered research paper writing agent workflow."""

from .project import Project
from .utils.config import SuiteConfig, load_config

__version__ = "0.1.0"

__all__ = ["Project", "SuiteConfig", "load_config"]
