# Changes to the Dabao SDK

Copy the contents of this folder over the Dabao SDK folder. It adds the key vault and the fleet client that the engine node is built with.

| Path | What it is |
|---|---|
| bao_flash.sh and bao_flash.bat | The SDK build scripts, with the key vault and fleet builds added |
| bao1x_mmu_keyvault.ld | Linker script for a build with the key vault |
| src/mmu | The MMU sandbox with the key vault page and its machine mode services |
| src/fleet | The fleet client, its link to the network bridge and the Mbed TLS port |
| examples/keyvault | Makes a device key in the vault and signs with it |
| examples/fleet_client | The fleet client on its own, without the ECU |
| tools | The network bridge and a fleet test for a board in the emulator |
| third_party/mbedtls | Where Mbed TLS 3.6.5 goes, see the note inside |

An example folder opts in with empty files. A file named bao_mmu builds with the MMU sandbox, bao_keyvault adds the key vault and bao_fleet adds the fleet client with Mbed TLS.
