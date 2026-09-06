from abc import ABC, abstractmethod

class BaseAdapter(ABC):
    @abstractmethod
    async def start(self):
        """Start the messaging adapter (polling / webhook)."""

    @abstractmethod
    async def stop(self):
        """Gracefully stop the adapter."""
