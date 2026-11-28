"""Encodage minimal de messages OSC 1.0 (UDP), sans bibliothèque externe."""
import socket
import struct


def _chaine(texte):
    donnees = texte.encode("utf-8") + b"\x00"
    return donnees + b"\x00" * ((4 - len(donnees) % 4) % 4)


def encoder(adresse, *arguments):
    """Renvoie les octets d'un message OSC. Arguments : int, float ou str."""
    types = ","
    corps = b""
    for valeur in arguments:
        if isinstance(valeur, bool):
            valeur = int(valeur)
        if isinstance(valeur, int):
            types += "i"
            corps += struct.pack(">i", valeur)
        elif isinstance(valeur, float):
            types += "f"
            corps += struct.pack(">f", valeur)
        else:
            types += "s"
            corps += _chaine(str(valeur))
    return _chaine(adresse) + _chaine(types) + corps


def decoder(paquet):
    """Décode un message OSC simple (pour les tests et le MiniMad simulé)."""
    def lire_chaine(position):
        fin = paquet.index(b"\x00", position)
        texte = paquet[position:fin].decode("utf-8")
        position = fin + 1
        position += (4 - position % 4) % 4
        return texte, position

    adresse, pos = lire_chaine(0)
    if pos >= len(paquet):
        return adresse, []
    types, pos = lire_chaine(pos)
    arguments = []
    for t in types[1:]:
        if t == "i":
            arguments.append(struct.unpack(">i", paquet[pos:pos + 4])[0])
            pos += 4
        elif t == "f":
            arguments.append(round(struct.unpack(">f", paquet[pos:pos + 4])[0], 4))
            pos += 4
        elif t == "s":
            texte, pos = lire_chaine(pos)
            arguments.append(texte)
    return adresse, arguments


class EmetteurOSC:
    """Envoie depuis un port fixe, comme TouchOSC : le MiniMad peut y renvoyer son état."""

    def __init__(self, port_local=None):
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if port_local:
            try:
                self._socket.bind(("0.0.0.0", int(port_local)))
            except OSError:
                pass  # port pris : on envoie quand même, sans retour d'état

    def recevoir(self):
        donnees, (hote, _) = self._socket.recvfrom(65536)
        return hote, decoder(donnees)

    def envoyer(self, hote, port, adresse, *arguments):
        self._socket.sendto(encoder(adresse, *arguments), (hote, int(port)))
