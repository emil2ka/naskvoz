// Числа закрытого прогона — единственное место, откуда их берут слайд 3, текст питча,
// режим докладчика и шпаргалка (PDF).
//
// Воскресенье, после закрытого прогона (closed_run/details/summary.json уже есть):
//   python3 web/pitch/make_pdf.py --closed
// Команда сама впишет числа сюда и пересоберёт оба PDF. Можно и руками — числа без кавычек, дробь через точку.
//
// Пока поле null, на слайде стоит число открытых данных с пометкой «открытые данные».
//   date        когда был прогон, текст: "29.11, 10:00"
//   cut_share   доля площади деталей, закрытая остатками, %        (cutting.share × 100)
//   cut_bound   потолок для этих данных: больше не закрыть, %      (cutting.bound_share × 100)
//   cut_errors  ошибок validate.py                                 (строка validate.py в выводе tools/closed.py)
//   parts_from  деталей вырезано из остатков                       (cutting.from_remnants)
//   parts_total деталей всего                                      (cutting.parts)
//   questions   вопросов ассистенту                                (assistant.questions)
//   to_manager  из них «уточню у менеджера»: позиции нет в базе    (assistant.types.unknown)
window.CLOSED = {
  "date": null,
  "cut_share": null,
  "cut_bound": null,
  "cut_errors": null,
  "parts_from": null,
  "parts_total": null,
  "questions": null,
  "to_manager": null
};
