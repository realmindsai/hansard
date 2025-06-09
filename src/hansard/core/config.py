"""
Configuration management for hansard processing.
"""
from dataclasses import dataclass
from typing import Optional
from .exceptions import ConfigurationError


@dataclass
class Config:
    """Configuration settings for hansard processing."""
    
    # Database settings
    db_path: str = "parliament_hansard.db"
    
    # LLM settings
    llm_model: str = "mlx-community/phi-4-4bit"
    use_hybrid: bool = True
    
    # Processing settings
    batch_size: int = 50
    force_reprocess: bool = False
    
    # Logging
    log_output_stderr: bool = True
    
    @classmethod
    def from_args(cls, args) -> 'Config':
        """Create config from command line arguments."""
        return cls(
            db_path=getattr(args, 'db', cls.db_path),
            use_hybrid=not getattr(args, 'no_hybrid', False),
            force_reprocess=getattr(args, 'force', False),
            batch_size=getattr(args, 'batch_size', cls.batch_size),
        )
    
    def validate(self) -> None:
        """Validate configuration settings."""
        if not self.db_path:
            raise ConfigurationError("Database path cannot be empty")
        
        if self.batch_size <= 0:
            raise ConfigurationError("Batch size must be positive")
        
        if not self.llm_model:
            raise ConfigurationError("LLM model cannot be empty")
