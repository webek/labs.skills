# Bike Rental — idea from the client (reference project for factory evaluation)

We rent city bikes from three stations. Today customers phone us and we write bookings in a spreadsheet. We want a simple web application:

- Customers register with email and password, see the stations and how many bikes are free, and book a bike for a time slot (1–8 hours) up to 7 days ahead.
- A customer can cancel a booking free of charge until 2 hours before it starts.
- Station staff see today's bookings for their station and mark a bike as handed out and returned.
- The owner manages stations and the number of bikes per station, and sees a monthly report of bookings per station.
- Prices: 15 PLN for the first hour, 10 PLN for each next hour; payment happens at the station (no online payment).
- About 2,000 customers, peaks of 50 bookings per hour on summer weekends.
- Hosting in the EU, budget for running costs up to 200 PLN per month. The spreadsheet history (about 4,000 rows) should be imported.
