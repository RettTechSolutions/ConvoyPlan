/**
 * Verkleinert ein Foto vor dem Hochladen. Das spart Datenvolumen, und beim
 * neuen Kodieren bleiben die Metadaten zurück: Wer Ort und Zeit braucht, liest
 * sie vorher (`exif.ts`).
 *
 * Immer nur ein Bild zur Zeit aufrufen. Ein Foto vom Telefon belegt dekodiert
 * rund 50 MB, und ältere Geräte beenden die Seite, wenn mehrere zugleich liegen.
 */

const GUETE = 0.85;

interface Quelle {
	bild: CanvasImageSource;
	breite: number;
	hoehe: number;
	schliessen: () => void;
}

async function dekodieren(datei: Blob): Promise<Quelle> {
	try {
		const b = await createImageBitmap(datei, { imageOrientation: 'from-image' });
		return { bild: b, breite: b.width, hoehe: b.height, schliessen: () => b.close() };
	} catch {
		// Ältere Browser kennen die Funktion oder diese Drehung nicht, und manche
		// lesen HEIC nur im <img>. Das dreht von selbst nach EXIF.
		const adresse = URL.createObjectURL(datei);
		const img = new Image();
		const schliessen = () => {
			img.removeAttribute('src');
			URL.revokeObjectURL(adresse);
		};
		try {
			img.src = adresse;
			await img.decode();
		} catch (e) {
			schliessen();
			throw e;
		}
		return { bild: img, breite: img.naturalWidth, hoehe: img.naturalHeight, schliessen };
	}
}

/** JPEG mit höchstens `kante` Pixeln an der langen Seite. Wirft, wenn das Bild nicht lesbar ist. */
export async function verkleinern(datei: Blob, kante = 1600): Promise<Blob> {
	const quelle = await dekodieren(datei);
	const flaeche = document.createElement('canvas');
	try {
		const faktor = Math.min(1, kante / Math.max(quelle.breite, quelle.hoehe));
		flaeche.width = Math.max(1, Math.round(quelle.breite * faktor));
		flaeche.height = Math.max(1, Math.round(quelle.hoehe * faktor));
		const ctx = flaeche.getContext('2d');
		if (!ctx) throw new Error('Leinwand nicht verfügbar');
		// Durchsichtiges würde im JPEG sonst schwarz.
		ctx.fillStyle = '#fff';
		ctx.fillRect(0, 0, flaeche.width, flaeche.height);
		ctx.imageSmoothingQuality = 'high';
		ctx.drawImage(quelle.bild, 0, 0, flaeche.width, flaeche.height);
		const blob = await new Promise<Blob | null>((fertig) => flaeche.toBlob(fertig, 'image/jpeg', GUETE));
		if (!blob) throw new Error('Bild nicht kodierbar');
		return blob;
	} finally {
		quelle.schliessen();
		// Safari gibt den Speicher einer Leinwand sonst erst irgendwann frei und
		// verweigert vorher weitere.
		flaeche.width = flaeche.height = 0;
	}
}
