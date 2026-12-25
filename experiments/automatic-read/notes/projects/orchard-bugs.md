# Orchard Bugs
## Inbox misses home tab
The home tab never posts a completion message because it is created before the inbox listener attaches. Fix is to attach the listener in the constructor.
## Install warnings
make install prints deprecation warnings from the bundled icon library. Harmless; pin the library to version 4 until the upstream fix ships.
