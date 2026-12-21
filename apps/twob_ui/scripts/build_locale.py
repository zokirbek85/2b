"""Writes twob_ui/locale/uz.po and ru.po from the table below (one place for all three languages).

    python3 apps/twob_ui/scripts/build_locale.py
    bench --site <site> execute frappe.gettext.translate.compile_translations --kwargs "{'target_app': 'twob_ui', 'force': True}"

English is the source text in the code. Uzbek is Latin script, written with the plain apostrophe as in
the existing ERPNext Uzbek translations.
"""
import pathlib

LOCALE = pathlib.Path(__file__).resolve().parents[1] / "twob_ui" / "locale"

# English: (uz, ru)
T = {
	# navigation
	"TwoB Home": ("Bosh sahifa", "Главная"),
	"TwoB Buying": ("Sotib olish", "Закупки"),
	"TwoB Selling": ("Sotish", "Продажи"),
	"TwoB Bank and Cash": ("Bank va kassa", "Банк и касса"),
	"TwoB Stock": ("Ombor", "Склад"),
	"TwoB Manufacturing": ("Ishlab chiqarish", "Производство"),
	"TwoB Accounting": ("Buxgalteriya", "Бухгалтерия"),
	"TwoB Fixed Assets": ("Asosiy vositalar", "Основные средства"),
	"TwoB Payroll": ("Ish haqi", "Заработная плата"),
	"TwoB Taxes": ("Soliqlar", "Налоги"),
	"TwoB Reports": ("Hisobotlar", "Отчёты"),
	"TwoB Approvals": ("Hujjatlarni tasdiqlash", "Согласование документов"),
	"TwoB Company and Users": ("Korxona va foydalanuvchilar", "Компания и пользователи"),
	"TwoB Settings": ("Sozlamalar", "Настройки"),
	"Approvals": ("Hujjatlarni tasdiqlash", "Согласование документов"),
	"Company and Users": ("Korxona va foydalanuvchilar", "Компания и пользователи"),
	"2B Home": ("2B bosh sahifa", "Главная 2B"),
	"TwoB Ledger": ("Buxgalteriya yozuvlari", "Бухгалтерские проводки"),
	"TwoB Pending Approvals": ("Tasdiqlashni kutayotganlar", "Ожидают согласования"),
	"TwoB UI": ("2B", "2B"),
	# home page
	"Business unit": ("Biznes bo'linma", "Бизнес-единица"),
	"All business units": ("Barcha bo'linmalar", "Все подразделения"),
	"TIN": ("STIR", "ИНН"),
	"Not set up yet": ("Hali sozlanmagan", "Ещё не настроено"),
	"No access": ("Ruxsat yo'q", "Нет доступа"),
	"Cash and bank": ("Pul mablag'lari", "Денежные средства"),
	"Stock and inventories": ("Tovar-moddiy zaxiralar", "Товарно-материальные запасы"),
	"Financial result": ("Moliyaviy natija", "Финансовый результат"),
	"Waiting for your approval": ("Sizning tasdig'ingizni kutmoqda", "Ожидают вашего согласования"),
	"Nothing is waiting for you.": ("Sizni kutayotgan hujjat yo'q.", "Документов на согласование нет."),
	"level {0} of {1}": ("{1} bosqichdan {0}-si", "уровень {0} из {1}"),
	"All {0}": ("Barchasi: {0}", "Все: {0}"),
	"Recent postings": ("Oxirgi operatsiyalar", "Последние операции"),
	"Alerts": ("Muhim ogohlantirishlar", "Важные уведомления"),
	"No alerts.": ("Ogohlantirish yo'q.", "Уведомлений нет."),
	"No company is assigned to you. Ask your company administrator.":
		("Sizga korxona biriktirilmagan. Korxona administratoriga murojaat qiling.",
		 "Вам не назначена компания. Обратитесь к администратору компании."),
	"Figures come from posted ledger entries (GL Entry) that you may read. Balances are at the end of the period; income and expenses are movements within it.":
		("Ko'rsatkichlar siz o'qish huquqiga ega bo'lgan buxgalteriya yozuvlaridan (GL Entry) olinadi. Qoldiqlar davr oxiriga, daromad va xarajatlar davr ichidagi aylanma bo'yicha.",
		 "Показатели рассчитаны по проведённым бухгалтерским записям (GL Entry), которые вам доступны. Остатки на конец периода; доходы и расходы — обороты за период."),
	"GL Entry: balance at the end of the period, accounts of type {0}":
		("GL Entry: davr oxiridagi qoldiq, {0} turidagi schyotlar", "GL Entry: остаток на конец периода, счета типа {0}"),
	"GL Entry: movement in the period, {0} accounts": ("GL Entry: davr aylanmasi, {0} schyotlari", "GL Entry: обороты за период, счета {0}"),
	"GL Entry: movement in the period, {0} accounts, cost center":
		("GL Entry: davr aylanmasi, {0} schyotlari, xarajatlar markazi", "GL Entry: обороты за период, счета {0}, центр затрат"),
	"Income minus expense of the period": ("Davr daromadlari minus xarajatlari", "Доходы минус расходы за период"),
	"No active approval rule for {0}: they cannot be posted in this company.":
		("{0} uchun faol tasdiqlash qoidasi yo'q: bu korxonada ular hisobga o'tkazilmaydi.",
		 "Нет активного правила согласования для {0}: в этой компании они не проводятся."),
	"purchase invoices": ("xarid hisob-fakturalari", "счетов поставщиков"),
	"payments": ("to'lovlar", "платежей"),
	"Overdue supplier invoices: {0}": ("Muddati o'tgan yetkazib beruvchi hisob-fakturalari: {0}", "Просроченные счета поставщиков: {0}"),
	"Overdue customer invoices: {0}": ("Muddati o'tgan mijoz hisob-fakturalari: {0}", "Просроченные счета клиентам: {0}"),
	"Approvals waiting for you longer than 3 days: {0}":
		("3 kundan ortiq tasdig'ingizni kutayotgan hujjatlar: {0}", "Ожидают вашего согласования более 3 дней: {0}"),
	"You have no access to this company.": ("Bu korxonaga ruxsatingiz yo'q.", "У вас нет доступа к этой компании."),
	"You have no access to this cost center.": ("Bu bo'linmaga ruxsatingiz yo'q.", "У вас нет доступа к этому подразделению."),
	"The start of the period is after its end.": ("Davr boshi uning oxiridan keyin.", "Начало периода позже его конца."),
	# module status
	"Works now": ("Hozir ishlaydi", "Работает сейчас"),
	"Not built yet": ("Hali qurilmagan", "Ещё не создано"),
	"Purchase invoices: create, check, send for approval, approve or reject; posting to the ledger after the final approval.":
		("Xarid hisob-fakturalari: yaratish, tekshirish, tasdiqlashga yuborish, tasdiqlash yoki rad etish; yakuniy tasdiqdan keyin hisobga o'tkazish.",
		 "Счета поставщиков: создание, проверка, отправка на согласование, согласование или отклонение; проведение после последнего согласования."),
	"Suppliers and items.": ("Yetkazib beruvchilar va tovarlar.", "Поставщики и номенклатура."),
	"Purchase orders and receipts work as in ERPNext; no 2B approval rule is set up for them.":
		("Xarid buyurtmalari va kirim hujjatlari ERPNext'dagidek ishlaydi; ular uchun 2B tasdiqlash qoidasi sozlanmagan.",
		 "Заказы и поступления работают как в ERPNext; правила согласования 2B для них не настроены."),
	"The requisites check (supplier TIN, invoice number and date) is a warning; making it mandatory waits for the Chief Accountant.":
		("Rekvizitlar tekshiruvi (yetkazib beruvchi STIR'i, hisob-faktura raqami va sanasi) hozircha ogohlantirish; majburiy qilish Bosh buxgalter qarorini kutmoqda.",
		 "Проверка реквизитов (ИНН поставщика, номер и дата счёта) пока предупреждение; обязательной её сделает решение главного бухгалтера."),
	"Sales invoices, with approval above the amount of the company's rule.":
		("Sotuv hisob-fakturalari, korxona qoidasidagi summadan oshsa tasdiqlash bilan.", "Счета клиентам, с согласованием выше суммы правила компании."),
	"Customers.": ("Mijozlar.", "Клиенты."),
	"Electronic invoices are not connected.": ("Elektron hisob-fakturalar ulanmagan.", "Электронные счета-фактуры не подключены."),
	"VAT on sales waits for the activation of the VAT rate (A3).":
		("Sotuvdagi QQS stavka faollashtirilishini kutmoqda (A3).", "НДС с продаж ждёт активации ставки НДС (A3)."),
	"Payments to suppliers, approved by the Chief Accountant.":
		("Yetkazib beruvchilarga to'lovlar, Bosh buxgalter tasdig'i bilan.", "Платежи поставщикам с согласованием главного бухгалтера."),
	"Bank statement import and bank connections are not built.":
		("Bank ko'chirmasini import qilish va bank bilan ulanish qurilmagan.", "Импорт банковских выписок и подключение банков не созданы."),
	"Who may add or change bank accounts is still open (D30).":
		("Bank hisobvarag'ini kim qo'shishi yoki o'zgartirishi hali hal qilinmagan (D30).", "Кто может добавлять или менять банковские счета, ещё не решено (D30)."),
	"Stock documents, with the 2B limits per warehouse operation.":
		("Ombor hujjatlari, har bir ombor operatsiyasi bo'yicha 2B cheklovlari bilan.", "Складские документы с ограничениями 2B по каждой складской операции."),
	"The home page shows stock only after the first stock posting.":
		("Bosh sahifa zaxiralarni birinchi ombor o'tkazmasidan keyin ko'rsatadi.",
		 "Главная показывает запасы только после первой складской проводки."),
	"Manufacturing is not built yet: cost allocation of cotton ginning (C1) and production rights come in phase 2.":
		("Ishlab chiqarish hali qurilmagan: paxta tozalash xarajatlarini taqsimlash (C1) va ishlab chiqarish huquqlari 2-bosqichda.",
		 "Производство ещё не создано: распределение затрат хлопкоочистки (C1) и права на производство — во 2-й фазе."),
	"Journal entries with approval, chart of accounts, cost centers, the 2B ledger report.":
		("Tasdiqlash bilan buxgalteriya yozuvlari, schyotlar rejasi, xarajatlar markazlari, 2B buxgalteriya yozuvlari hisoboti.",
		 "Проводки с согласованием, план счетов, центры затрат, отчёт 2B по проводкам."),
	"Trial balance (OSV), account card and correspondence sheet (C2, development version) from posted entries.":
		("Provodkalar asosida: aylanma-qoldiq qaydnomasi (OSV), schyot kartochkasi va shaxmatka (C2, ishlab chiqish versiyasi).",
		 "По проводкам: оборотно-сальдовая ведомость (ОСВ), карточка счёта и шахматка (C2, версия для разработки)."),
	"A cancellation in a later month is shown in that month's turnover; the rule is provisional until the Chief Accountant confirms it.":
		("Keyingi oyda qilingan bekor qilish o'sha oy aylanmasida ko'rinadi; bu qoida Bosh buxgalter tasdiqlaguncha vaqtinchalik.",
		 "Отмена в следующем месяце показывается в оборотах того месяца; правило временное до подтверждения главным бухгалтером."),
	"The NAS chart of accounts is a draft (A2, D26); until it is approved, ERPNext's standard chart is used.":
		("BHMS schyotlar rejasi qoralama (A2, D26); u tasdiqlanguncha ERPNext'ning standart rejasi ishlatiladi.",
		 "План счетов НСБУ — черновик (A2, D26); до его утверждения используется стандартный план ERPNext."),
	"Period closing (D29) and the 37 financial document types of A4 are closed.":
		("Davrni yopish (D29) va A4 dagi 37 ta moliyaviy hujjat turi yopiq.", "Закрытие периода (D29) и 37 финансовых типов документов A4 закрыты."),
	"Assets, with approval of acquisition, disposal and value adjustment.":
		("Asosiy vositalar: kirim, chiqim va qiymat o'zgarishi tasdiqlash bilan.", "Основные средства: поступление, выбытие и изменение стоимости с согласованием."),
	"Uzbek depreciation rules are not set up.": ("O'zbekiston amortizatsiya qoidalari sozlanmagan.", "Правила амортизации Узбекистана не настроены."),
	"Payroll approval and posting in one step (local development only, D15).":
		("Ish haqini tasdiqlash va bir bosqichda hisobga o'tkazish (faqat lokal ishlab chiqish, D15).",
		 "Согласование и проведение зарплаты одним шагом (только локальная разработка, D15)."),
	"Uzbek statutory payroll (income tax, social tax, pension) is not set up (G22).":
		("O'zbekiston ish haqi soliqlari (JShDS, ijtimoiy soliq, pensiya) sozlanmagan (G22).", "Налоги на зарплату Узбекистана (НДФЛ, соцналог, пенсия) не настроены (G22)."),
	"Frappe HR may be used only in development until the legal review (D2).":
		("Frappe HR huquqiy xulosagacha faqat ishlab chiqishda ishlatiladi (D2).", "Frappe HR до юридического заключения используется только в разработке (D2)."),
	"VAT setup register (draft, A3).": ("QQS sozlamalari reyestri (qoralama, A3).", "Реестр настроек НДС (черновик, A3)."),
	"The VAT rate is a draft and not active; VAT rounding is provisional (D25).":
		("QQS stavkasi qoralama, faol emas; QQS yaxlitlash vaqtinchalik (D25).", "Ставка НДС — черновик и не активна; округление НДС временное (D25)."),
	"Tax returns and e-invoices are not built.": ("Soliq hisobotlari va e-hisob-fakturalar qurilmagan.", "Налоговая отчётность и электронные счета-фактуры не созданы."),
	"2B ledger: the posted entries you may read.": ("2B buxgalteriya yozuvlari: siz ko'ra oladigan o'tkazmalar.", "Проводки 2B: проведённые записи, доступные вам."),
	"Approvals waiting for you.": ("Tasdig'ingizni kutayotgan hujjatlar.", "Документы, ожидающие вашего согласования."),
	"ERPNext's financial reports (general ledger, trial balance, balance sheet, profit and loss) are not open to 2B roles; opening them needs a decision of the Product Owner.":
		("ERPNext moliyaviy hisobotlari (bosh daftar, aylanma, balans, foyda va zarar) 2B rollariga ochilmagan; ochish uchun Product Owner qarori kerak.",
		 "Финансовые отчёты ERPNext (главная книга, оборотная ведомость, баланс, прибыли и убытки) закрыты для ролей 2B; открыть их может только решение Product Owner."),
	"Statutory forms (balance sheet, income statement) are not built yet.": ("Rasmiy shakllar (balans, moliyaviy natijalar) hali qurilmagan.", "Регламентированные формы (баланс, финансовые результаты) ещё не созданы."),
	"Approval requests, the approval log that is never changed, and the approval rules (a rule changes only by two persons).":
		("Tasdiqlash so'rovlari, o'zgarmas tasdiqlash jurnali va tasdiqlash qoidalari (qoida faqat ikki kishi tomonidan o'zgartiriladi).",
		 "Запросы на согласование, неизменяемый журнал согласований и правила (правило меняют только два человека)."),
	"Company details; users and their access, changed by two administrators; disabling and enabling accounts.":
		("Korxona rekvizitlari; foydalanuvchilar va ularning huquqlari ikki administrator tomonidan o'zgartiriladi; akkauntlarni o'chirish va qayta yoqish.",
		 "Реквизиты компании; пользователи и их доступ меняют два администратора; отключение и включение учётных записей."),
	"The TIN is shown on the home page once it is entered in the company details.":
		("STIR korxona rekvizitlariga kiritilgach, bosh sahifada ko'rinadi.",
		 "ИНН появится на главной, когда его введут в реквизитах компании."),
	"Security settings, accounting frameworks, rule sets and chart templates, all under dual control.":
		("Xavfsizlik sozlamalari, buxgalteriya hisobi tizimlari, qoidalar to'plamlari va schyotlar rejasi shablonlari, barchasi ikki kishilik nazoratda.",
		 "Настройки безопасности, системы учёта, наборы правил и шаблоны планов счетов — всё под двойным контролем."),
	"Rule sets and chart templates are drafts awaiting verification by the Chief Accountant (A1, A2).":
		("Qoidalar to'plamlari va schyotlar rejasi shablonlari Bosh buxgalter tekshiruvini kutayotgan qoralamalar (A1, A2).",
		 "Наборы правил и шаблоны планов счетов — черновики, ждут проверки главного бухгалтера (A1, A2)."),
	# approval panel of twob_core (it has no translations of its own)
	"Approval": ("Tasdiqlash", "Согласование"),
	"level": ("bosqich", "уровень"),
	"Approved": ("Tasdiqlangan", "Согласовано"),
	"Invalidated": ("Bekor bo'lgan", "Недействительно"),
	"History": ("Tarix", "История"),
	"Approval history": ("Tasdiqlash tarixi", "История согласования"),
	"No approval history.": ("Tasdiqlash tarixi yo'q.", "Истории согласования нет."),
	"Send for approval": ("Tasdiqlashga yuborish", "Отправить на согласование"),
	"Approve": ("Tasdiqlash", "Согласовать"),
	"Reject": ("Rad etish", "Отклонить"),
	"Approve {0}": ("Tasdiqlash: {0}", "Согласовать: {0}"),
	"Reject {0}": ("Rad etish: {0}", "Отклонить: {0}"),
	"Create corrected copy": ("Tuzatilgan nusxa yaratish", "Создать исправленную копию"),
	"Corrected copy of rejected {0}": ("Rad etilgan {0} hujjatining tuzatilgan nusxasi", "Исправленная копия отклонённого {0}"),
	"This document was rejected and is permanently blocked. Create a corrected copy.":
		("Hujjat rad etilgan va butunlay bloklangan. Tuzatilgan nusxasini yarating.", "Документ отклонён и заблокирован навсегда. Создайте исправленную копию."),
	"Request cancellation": ("Bekor qilishni so'rash", "Запросить отмену"),
	"Reason for cancellation": ("Bekor qilish sababi", "Причина отмены"),
	"Request cancellation of {0}": ("Bekor qilishni so'rash: {0}", "Запросить отмену: {0}"),
	"Request disposal approval": ("Hisobdan chiqarishni tasdiqlashga yuborish", "Отправить выбытие на согласование"),
	"Request payroll posting approval": ("Ish haqi o'tkazmasini tasdiqlashga yuborish", "Отправить проведение зарплаты на согласование"),
	"Dispose": ("Hisobdan chiqarish", "Выбытие"),
	"Post Payroll": ("Ish haqini o'tkazish", "Проведение зарплаты"),
	"Activate (second person)": ("Faollashtirish (ikkinchi shaxs)", "Активировать (второе лицо)"),
	"Activate {0}": ("Faollashtirish: {0}", "Активировать: {0}"),
	# purchase invoice warning
	"supplier TIN": ("yetkazib beruvchi STIR'i", "ИНН поставщика"),
	"supplier invoice number": ("hisob-faktura raqami", "номер счёта поставщика"),
	"supplier invoice date": ("hisob-faktura sanasi", "дата счёта поставщика"),
	"Requisites missing: {0}. Check them before you send the invoice for approval.":
		("Rekvizitlar yetishmaydi: {0}. Hujjatni tasdiqlashga yuborishdan oldin tekshiring.",
		 "Не хватает реквизитов: {0}. Проверьте их перед отправкой на согласование."),
	# ledger report
	"Select a company.": ("Korxonani tanlang.", "Выберите компанию."),
}


def esc(s):
	return s.replace("\\", "\\\\").replace('"', '\\"')


def main():
	LOCALE.mkdir(parents=True, exist_ok=True)
	for i, lang in enumerate(("uz", "ru")):
		lines = [f"# 2B UI ({lang}). Generated by apps/twob_ui/scripts/build_locale.py; edit the table there.",
		         'msgid ""', 'msgstr ""', f'"Language: {lang}\\n"', '"MIME-Version: 1.0\\n"',
		         '"Content-Type: text/plain; charset=UTF-8\\n"', '"Content-Transfer-Encoding: 8bit\\n"', ""]
		for en, tr in T.items():
			lines += [f'msgid "{esc(en)}"', f'msgstr "{esc(tr[i])}"', ""]
		(LOCALE / f"{lang}.po").write_text("\n".join(lines))
	print(len(T), "strings")


if __name__ == "__main__":
	main()
