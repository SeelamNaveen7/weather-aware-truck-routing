import { useState } from 'react'
import {
  getDefaultDepartureValues,
  parseLocationInput,
} from '../utils/weatherFormatters'

const LBS_TO_METRIC_TONS = 0.00045359237
const KG_TO_METRIC_TONS = 0.001

function validateFormValues(values) {
  const errors = {}
  const originTrimmed = values.origin.trim()
  const destTrimmed = values.destination.trim()

  if (originTrimmed.length < 2) {
    errors.origin = 'Enter an origin city, address, or "lat, lng" coordinate.'
  }
  if (destTrimmed.length < 2) {
    errors.destination =
      'Enter a destination city, address, or "lat, lng" coordinate.'
  }
  if (
    originTrimmed.length >= 2 &&
    destTrimmed.length >= 2 &&
    originTrimmed.toLowerCase() === destTrimmed.toLowerCase()
  ) {
    errors.destination = 'Destination must be different from origin.'
  }

  if (!values.departureDate) {
    errors.departureDate = 'Select a departure date.'
  }
  if (!values.departureTime) {
    errors.departureTime = 'Select a departure time.'
  }
  if (values.departureDate && values.departureTime) {
    const parsedDate = new Date(
      `${values.departureDate}T${values.departureTime}`
    )
    if (Number.isNaN(parsedDate.getTime())) {
      errors.departureDate = 'Enter a valid departure date and time.'
    }
  }

  const weightNum = Number(values.truckLoadWeight)
  if (!Number.isFinite(weightNum) || weightNum <= 0) {
    errors.truckLoadWeight = 'Enter a positive truck load weight.'
  } else {
    let metricTons = weightNum
    if (values.weightUnit === 'lbs') {
      metricTons = weightNum * LBS_TO_METRIC_TONS
    } else if (values.weightUnit === 'kg') {
      metricTons = weightNum * KG_TO_METRIC_TONS
    }
    if (metricTons < 0.1 || metricTons > 100) {
      errors.truckLoadWeight =
        'Cargo weight must convert to between 0.1 and 100 metric tons.'
    }
  }

  if (values.grossVehicleWeight.trim() !== '') {
    const grossNum = Number(values.grossVehicleWeight)
    if (!Number.isFinite(grossNum) || grossNum <= 0) {
      errors.grossVehicleWeight = 'Enter a positive gross vehicle weight.'
    } else {
      let grossTons = grossNum
      if (values.grossWeightUnit === 'lbs') {
        grossTons = grossNum * LBS_TO_METRIC_TONS
      } else if (values.grossWeightUnit === 'kg') {
        grossTons = grossNum * KG_TO_METRIC_TONS
      }
      if (grossTons < 0.1 || grossTons > 100) {
        errors.grossVehicleWeight =
          'Gross weight must convert to between 0.1 and 100 metric tons.'
      }
    }
  }

  return errors
}

export default function RouteForm({ onSubmit, isLoading }) {
  const defaults = getDefaultDepartureValues()
  const [formValues, setFormValues] = useState({
    origin: '',
    destination: '',
    departureDate: defaults.departureDate,
    departureTime: defaults.departureTime,
    truckLoadWeight: '25000',
    weightUnit: 'lbs',
    grossVehicleWeight: '',
    grossWeightUnit: 'lbs',
    checkpointInterval: '25',
  })
  const [fieldErrors, setFieldErrors] = useState({})

  const handleChange = (event) => {
    const { name, value } = event.target
    setFormValues((prev) => ({ ...prev, [name]: value }))
    if (fieldErrors[name]) {
      setFieldErrors((prev) => ({ ...prev, [name]: '' }))
    }
  }

  const handleSubmit = (event) => {
    event.preventDefault()
    const errors = validateFormValues(formValues)
    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors)
      return
    }

    setFieldErrors({})
    const departureIso = new Date(
      `${formValues.departureDate}T${formValues.departureTime}`
    ).toISOString()

    const payload = {
      origin: parseLocationInput(formValues.origin),
      destination: parseLocationInput(formValues.destination),
      departure_datetime: departureIso,
      truck_load_weight: Number(formValues.truckLoadWeight),
      weight_unit: formValues.weightUnit,
      checkpoint_interval_miles: Number(formValues.checkpointInterval),
    }
    if (formValues.grossVehicleWeight.trim() !== '') {
      payload.gross_vehicle_weight = Number(formValues.grossVehicleWeight)
      payload.gross_weight_unit = formValues.grossWeightUnit
    }

    onSubmit(payload)
  }

  return (
    <form className="route-form" onSubmit={handleSubmit} noValidate>
      <div className="form-header">
        <h2>Plan Truck Route</h2>
        <p>Enter trip details to evaluate up to 3 routes and weather risks.</p>
      </div>

      <div className="field-group">
        <label htmlFor="origin">Origin</label>
        <input
          id="origin"
          name="origin"
          type="text"
          value={formValues.origin}
          onChange={handleChange}
          placeholder="e.g., Chicago, IL or 41.8781, -87.6298"
          aria-invalid={Boolean(fieldErrors.origin)}
        />
        {fieldErrors.origin && (
          <span className="field-error" role="alert">
            {fieldErrors.origin}
          </span>
        )}
      </div>

      <div className="field-group">
        <label htmlFor="destination">Destination</label>
        <input
          id="destination"
          name="destination"
          type="text"
          value={formValues.destination}
          onChange={handleChange}
          placeholder="e.g., Naperville, IL or 41.7508, -88.1535"
          aria-invalid={Boolean(fieldErrors.destination)}
        />
        {fieldErrors.destination && (
          <span className="field-error" role="alert">
            {fieldErrors.destination}
          </span>
        )}
      </div>

      <div className="field-row">
        <div className="field-group">
          <label htmlFor="departureDate">Departure Date</label>
          <input
            id="departureDate"
            name="departureDate"
            type="date"
            value={formValues.departureDate}
            onChange={handleChange}
            aria-invalid={Boolean(fieldErrors.departureDate)}
          />
          {fieldErrors.departureDate && (
            <span className="field-error" role="alert">
              {fieldErrors.departureDate}
            </span>
          )}
        </div>

        <div className="field-group">
          <label htmlFor="departureTime">Departure Time</label>
          <input
            id="departureTime"
            name="departureTime"
            type="time"
            value={formValues.departureTime}
            onChange={handleChange}
            aria-invalid={Boolean(fieldErrors.departureTime)}
          />
          {fieldErrors.departureTime && (
            <span className="field-error" role="alert">
              {fieldErrors.departureTime}
            </span>
          )}
        </div>
      </div>

      <div className="field-row">
        <div className="field-group">
          <label htmlFor="truckLoadWeight">Cargo Load Weight</label>
          <input
            id="truckLoadWeight"
            name="truckLoadWeight"
            type="number"
            step="0.1"
            min="0.1"
            value={formValues.truckLoadWeight}
            onChange={handleChange}
            aria-invalid={Boolean(fieldErrors.truckLoadWeight)}
          />
          {fieldErrors.truckLoadWeight && (
            <span className="field-error" role="alert">
              {fieldErrors.truckLoadWeight}
            </span>
          )}
        </div>

        <div className="field-group">
          <label htmlFor="weightUnit">Cargo Unit</label>
          <select
            id="weightUnit"
            name="weightUnit"
            value={formValues.weightUnit}
            onChange={handleChange}
          >
            <option value="lbs">Pounds (lbs)</option>
            <option value="tons">Metric Tons (t)</option>
            <option value="kg">Kilograms (kg)</option>
          </select>
        </div>
      </div>

      <p className="field-hint">
        Cargo weight is used for weather wind-load rules (&gt;30,000 lbs and
        &gt;40,000 lbs).
      </p>

      <div className="field-row">
        <div className="field-group">
          <label htmlFor="grossVehicleWeight">
            Gross Vehicle Weight (Optional)
          </label>
          <input
            id="grossVehicleWeight"
            name="grossVehicleWeight"
            type="number"
            step="0.1"
            min="0.1"
            placeholder="Defaults to cargo"
            value={formValues.grossVehicleWeight}
            onChange={handleChange}
            aria-invalid={Boolean(fieldErrors.grossVehicleWeight)}
          />
          {fieldErrors.grossVehicleWeight && (
            <span className="field-error" role="alert">
              {fieldErrors.grossVehicleWeight}
            </span>
          )}
        </div>

        <div className="field-group">
          <label htmlFor="grossWeightUnit">GVW Unit</label>
          <select
            id="grossWeightUnit"
            name="grossWeightUnit"
            value={formValues.grossWeightUnit}
            onChange={handleChange}
          >
            <option value="lbs">Pounds (lbs)</option>
            <option value="tons">Metric Tons (t)</option>
            <option value="kg">Kilograms (kg)</option>
          </select>
        </div>
      </div>

      <p className="field-hint">
        Gross vehicle weight (GVW) is used for OpenRouteService HGV road and
        bridge restrictions.
      </p>

      <div className="field-group">
        <label htmlFor="checkpointInterval">Weather Checkpoint Interval</label>
        <select
          id="checkpointInterval"
          name="checkpointInterval"
          value={formValues.checkpointInterval}
          onChange={handleChange}
        >
          <option value="10">Every 10 miles (Detailed)</option>
          <option value="25">Every 25 miles (Standard)</option>
          <option value="50">Every 50 miles (Long-haul)</option>
        </select>
      </div>

      <button type="submit" className="submit-btn" disabled={isLoading}>
        {isLoading ? 'Analyzing Routes & Weather...' : 'Find Safest Truck Route'}
      </button>
    </form>
  )
}
