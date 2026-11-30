from cereal import car, log

cs = car.CarState.new_message()

assert not cs.brakeLights
assert not cs.brakeLightsValid
print("PASS: CarState schema defaults")

cs.brakeLights = True
cs.brakeLightsValid = True

assert cs.brakeLights
assert cs.brakeLightsValid
print("PASS: CarState schema field assignment")

event = log.Event.new_message()
cs = event.init("carState")

cs.brakeLights = True
cs.brakeLightsValid = True
cs.canValid = True
cs.brakePressed = False

data = event.to_bytes()

with log.Event.from_bytes(data) as decoded:
  assert decoded.carState.brakeLights
  assert decoded.carState.brakeLightsValid
  assert decoded.carState.canValid
  assert not decoded.carState.brakePressed

print("PASS: Cereal Event serialization")
