# 2B demo: qanday ochiladi va nimani ko'rsatadi

Holat: 2026-12-21, faqat lokal DEV. Production yoki pilot uchun tayyor emas.

## 1. Ochish

1. Docker Desktop ishlab turgan bo'lsin.
2. Brauzerda oching: **http://demo.localhost:8092**
3. Quyidagi foydalanuvchilardan biri bilan kiring. Parol hammasiga bir xil. U repozitoriyda saqlanmaydi: `deploy/dev/.env` faylidagi `TWOB_DEMO_PASSWORD` qatorida turadi (faqat shu lokal demo sayt uchun).

| Kirish nomi | Rol |
|---|---|
| `buxgalter@demo.test` | Buxgalter |
| `bosh.buxgalter@demo.test` | Bosh buxgalter |
| `moliya.direktor@demo.test` | Moliya direktori |
| `direktor@demo.test` | Direktor |
| `korxona.admin@demo.test` | Korxona administratori |
| `kuzatuvchi@demo.test` | Oddiy kuzatuvchi (2B Auditor) |
| `xarid@demo.test` | Xarid menejeri |

Bir vaqtda ikki rolda ishlash uchun ikkinchisini brauzerning maxfiy (inkognito) oynasida oching.

Demo korxona: "2B Demo MChJ". Barcha hujjatlar DEMO deb belgilangan. Real korxona ma'lumoti yo'q.

## 2. Bosh sahifa

| Ko'rsatkich | Qayerdan olinadi |
|---|---|
| Pul mablag'lari, debitorlik, kreditorlik, zaxiralar | Buxgalteriya yozuvlari (GL Entry), davr oxiridagi qoldiq |
| Daromad, xarajat, moliyaviy natija | Buxgalteriya yozuvlari, davr ichidagi aylanma |
| Sizning tasdig'ingizni kutmoqda | 2B tasdiqlash so'rovlari, faqat siz qaror bera oladiganlari |
| Oxirgi operatsiyalar | Oxirgi o'tkazilgan hujjatlar |
| Muhim ogohlantirishlar | Muddati o'tgan fakturalar, 3 kundan ortiq kutayotgan tasdiqlar, yo'q tasdiqlash qoidalari |

Ma'lumot bo'lmasa "Mavjud emas", sozlanmagan bo'lsa "Hali sozlanmagan", huquq bo'lmasa "Ruxsat yo'q" yoziladi. Taxminiy raqam ko'rsatilmaydi.

## 3. Birinchi ish jarayoni: xarid hujjati (5 daqiqa)

1. **Buxgalter** kiradi: Sotib olish → Xarid fakturasi → Yangi. Yetkazib beruvchi `DEMO Paxta Servis MChJ`, mahsulot `DEMO-XIZMAT`, narx 30 000 000. Saqlaydi.
2. Rekvizitlar yetishmasa, sariq ogohlantirish chiqadi (STIR, faktura raqami, faktura sanasi). Bu ogohlantirish, taqiq emas.
3. **Tasdiqlash → Tasdiqlashga yuborish.** Yuqorida "Tasdiqlash: Kutilmoqda (bosqich 1/1)" ko'rinadi.
4. **Bosh buxgalter** kiradi. Hujjat bosh sahifada turadi. Ochadi: **Tasdiqlash → Tasdiqlash** yoki **Rad etish** (sabab majburiy).
5. Oxirgi tasdiqdan keyin hujjat avtomatik o'tkaziladi: Dt xarajat, Kt yetkazib beruvchi. Bu 2B'ning tasdiqlangan qoidasi (D13).
6. **Tasdiqlash → Tarix**: kim, qachon, nima qilgani.
7. **Hisobotlar → Buxgalteriya yozuvlari**: shu hujjatning yozuvlari. Bosh sahifadagi raqamlar ham o'zgaradi.

Tayyor misollar:

| Hujjat | Summa | Holat |
|---|---:|---|
| ACC-PINV-2026-00001 | 4 500 000 | Chegaradan past, tasdiqsiz o'tkazilgan |
| ACC-PINV-2026-00002 | 25 000 000 | Tasdiqlangan, o'tkazilgan, to'langan |
| ACC-PINV-2026-00003 | 150 000 000 | Bosh buxgalter tasdiqlagan, **Direktorni kutmoqda** |
| ACC-PINV-2026-00004 | 12 000 000 | Rad etilgan, butunlay bloklangan |
| ACC-PINV-2026-00005 | 8 000 000 | Rekvizitsiz qoralama |

Xarid qoidasi (demo): 10 mln so'mdan past hujjatni buxgalterning o'zi o'tkazadi; 10 mln dan Bosh buxgalter; 100 mln dan Bosh buxgalter va Direktor.

## 4. Buxgalteriya hisobotlari: OSV, kartochka, shaxmatka (3 daqiqa)

`bosh.buxgalter@demo.test` bilan kiring, chapdan **Buxgalteriya** ni oching.

1. **Aylanma-qoldiq qaydnomasi (OSV)**, davr 01.12.2026–31.12.2026. Yuqorida uchta yashil summa: debet = kredit. Aylanma 394 500 000, oxirgi qoldiq 344 500 000.
2. `Cash - DEMO` ustiga bosing: **Schyot kartochkasi** ochiladi. Kirim 300 000 000, chiqim 25 000 000, qoldiq 275 000 000. OSV dagi qoldiq bilan bir xil.
3. Hujjat raqamiga bosing: hujjat yon oynada ochiladi.
4. **Shaxmatka**: qatorda debet, ustunda kredit schyoti. Jami 394 500 000, OSV aylanmasi bilan bir xil. Summaga bosing: shu katakdagi hujjatlar chiqadi.
5. `korxona.admin@demo.test` bilan kirsangiz, bu hisobotlar yopiq: server ruxsat bermaydi.

Demo'da bekor qilingan hujjat yo'q. Bekor qilish qoidalari sinov saytida tekshirilgan: [ledger-reports.md](../architecture/ledger-reports.md).

## 5. Rollar

| Rol | Ko'radi | Yaratadi | Tasdiqlaydi | Qila olmaydi |
|---|---|---|---|---|
| Buxgalter | Moliyaviy raqamlar, hujjatlar, yozuvlar | Xarid va savdo fakturasi, to'lov, jurnal yozuvi, kontragent | Yo'q | O'z hujjatini tasdiqlash; qoidani o'zgartirish |
| Bosh buxgalter | Xuddi shular va tasdiqlash qoidalari | Xarid va savdo fakturasi, to'lov, jurnal yozuvi | Xarid (10 mln dan), to'lov, jurnal yozuvi | O'zi so'ragan hujjatni tasdiqlash |
| Moliya direktori | Xuddi shular | To'lov, jurnal yozuvi | To'lov (50 mln dan) va jurnal yozuvining (100 mln dan) 2-bosqichi; savdo fakturasi (200 mln dan) | Xarid fakturasi yaratish |
| Direktor | Moliyaviy raqamlar, hujjatlar | Asosiy vosita | Xaridning 2-bosqichi (100 mln dan), asosiy vosita | Faktura, to'lov, jurnal yozuvi yaratish |
| Korxona administratori | Hujjatlar, foydalanuvchilar, korxona rekvizitlari | Tasdiqlash qoidasi qoralamasi | Moliyaviy hujjatlarni emas | Moliyaviy raqamlarni ko'rish ("Ruxsat yo'q") |
| Oddiy kuzatuvchi | Moliyaviy raqamlar, hujjatlar, tasdiqlash jurnali | Hech narsa | Yo'q | Yaratish, o'zgartirish |

Cheklovlar serverda tekshiriladi. Tugmani yashirish himoya hisoblanmaydi. To'liq jadval: [permission-matrix.md](../security/permission-matrix.md).

## 6. Nima ishlaydi, nima qurilmagan

| Modul | Hozir ishlaydi | Hali yo'q |
|---|---|---|
| Bosh sahifa | Real raqamlar, tasdiqlar, ogohlantirishlar | |
| Sotib olish | Faktura to'liq jarayoni | Buyurtma va qabul uchun 2B tasdiq qoidasi |
| Sotish | Faktura | Elektron hisob-faktura, QQS (A3 kutilmoqda) |
| Bank va kassa | To'lov va tasdiq | Bank ko'chirmasi, bank ulanishi (D30) |
| Ombor | Ombor hujjatlari va tasdiqlari | Demo'da zaxira yo'q |
| Ishlab chiqarish | | Butunlay qurilmagan (C1) |
| Buxgalteriya | Jurnal yozuvi, OSV, schyot kartochkasi, shaxmatka, 2B yozuvlar hisoboti | BHMS schyotlar rejasi qoralama (A2); davr yopish (D29) |
| Asosiy vositalar | Qabul, chiqarish, qayta baholash tasdig'i | O'zbekiston amortizatsiya qoidalari |
| Ish haqi | Tasdiq va o'tkazish (faqat DEV) | O'zbekiston soliq va ijtimoiy to'lovlari |
| Soliqlar | QQS sozlama reestri (qoralama) | Faol QQS stavkasi, soliq hisobotlari |
| Hisobotlar | OSV, schyot kartochkasi, shaxmatka, 2B yozuvlar, kutilayotgan tasdiqlar | Balans va foyda-zarar. ERPNext'ning o'z moliyaviy hisobotlari 2B rollariga yopiq |
| Hujjatlarni tasdiqlash | So'rovlar, jurnal, qoidalar | |
| Korxona va foydalanuvchilar | Rekvizitlar, huquqlar ikki administrator orqali | |
| Sozlamalar | Xavfsizlik va hisob sozlamalari, ikki kishilik nazorat | A1 va A2 qoralamalari tekshirilmagan |

Har bir modul sahifasining yuqorisida shu ma'lumot qisqacha yozilgan.

## 7. Ma'lum cheklovlar

- Demo ERPNext'ning standart schyotlar rejasida ishlaydi, QQS qatorlari yo'q. Bu BHMS bo'yicha hisob emas.
- ERPNext formalaridagi ayrim o'zbekcha tarjimalar noqulay yoki to'liq emas (masalan "Uy", "Elementlar").
- Hujjat ochilganda chap menyu ERPNext'ning o'z menyusiga o'tadi.
- Tasdiq kerak bo'lgan hujjatda ERPNext'ning "Yuborish" tugmasi ko'rinib turadi. Bosilsa, server rad etadi (G17).
- Pochta serveri ulanmagan, xat yuborilmaydi.
