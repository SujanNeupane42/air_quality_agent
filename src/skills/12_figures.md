WHEN: before any fig.savefig. The rules say when a figure is made; this adds what it must contain and how it is
checked.
1. Everything drawn is explained inside the figure, in plain words:
   - title: place, quantity, dataset and the period or time actually plotted;
   - every axis of every panel: quantity and unit ("PM2.5 (ug/m3)"); dates on the x-axis of a time series, with
     the time zone when hours are shown;
   - a legend entry for every line, marker, colour, band, error bar and reference line, saying what it is and how
     it was computed ("monthly mean +/- 1 SD across years", "WHO 24-hour guideline, 15 ug/m3"); a colour bar has a
     label with unit;
   - every annotation and abbreviation defined in the figure ("n = years per month", DJF = Dec-Feb);
   - the data in one small line: "OpenAQ reference monitors, newest readings, synced <time>", "GEOS-FP ML forecast,
     model run of <date>", "MERRA-2 CNN daily means";
   - no raw column or variable names (MERRA2_CNN_Surface_PM25, pm25, ilat) and no default labels anywhere.
2. Honest drawing: measurements, forecast and history are drawn as visibly different things (marker, colour,
   legend) and never joined into one line; missing values are gaps (NaN), never zeros; the same y-axis for places
   compared; a log y-axis when values span decades. Text readable, not overlapping and plain ASCII (ug/m3, deg,
   +/-, hyphens: no µ, ³, °, ± or \u escapes in code, those belong in the answer text); figsize at most 10x6 in,
   dpi 110.
3. Figure check, straight after the image comes back. Read from the image itself, not from the table:
   - every panel: the highest and the lowest point, its value (≈) and where it sits (month, year, time, place);
   - title period, axis labels with units, legend entries against what is drawn, the colour bar;
   - nothing empty, flat, cut off, overlapping or unreadable, and no spike the table does not have (a fill value
     or a wrong join rather than an event);
   - anything drawn that the figure itself does not explain is a FAIL, not a cosmetic.
   Compare each with the checked table, then write the note, one per figure:
   "Figure check <file>: <panel> max ≈<value> at <where>, min ≈<value> at <where> (table: <value>, <value>);
   title period, labels, legend OK; every element explained in the figure -> PASS", or "... -> FAIL: <what is wrong>".
   FAIL: correct the code, save again under the same name and check the new image the same way. Never answer on
   a FAIL and never explain one away. After two failed redraws, answer without the figure and say why.
